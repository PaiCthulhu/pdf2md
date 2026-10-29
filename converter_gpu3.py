"""
Conversor PDF -> Markdown com Docling, otimizado para máxima precisão
em documentos mistos (páginas nativas + páginas escaneadas), em inglês.

Ajustado para: Ryzen 7 5700X (8 núcleos), 32 GB RAM, RTX 4060 Ti (8 ou 16 GB).

Recursos
  - Detecção página a página: NATIVA (texto digital) ou ESCANEADA (sem texto,
    ou com camada de OCR invisível). Só as escaneadas levam OCR forçado.
  - Retomada: cada trecho convertido fica salvo em <nome>_docling/. Se a
    conversão for interrompida, basta rodar de novo que ela continua de onde parou.
  - Isolamento: o Docling roda num processo separado. Se uma página derrubar o
    Docling (crash nativo, sem mensagem de erro), o script reinicia o processo,
    isola a página culpada e a converte em modo seguro.
  - Figuras extraídas como PNG em <nome>_imagens/ e referenciadas no Markdown.
  - Prosa e títulos que o Docling deixa dentro da caixa de uma figura voltam ao
    lugar deles no Markdown (seção TEXTO DE DENTRO DAS FIGURAS).
  - Títulos no nível do sumário (marcadores) do PDF, quando houver: capítulo "#",
    seção "##", e assim por diante (seção NÍVEIS DOS TÍTULOS).
  - Links nas entradas da página de sumário do livro para os títulos do .md, com
    PDF2MD_LINKS_SUMARIO = 1 (Obsidian) ou 2 (GitHub/VS Code) (seção LINKS NO SUMÁRIO).
  - Relatório de qualidade por página (<nome>_qualidade.csv).
  - JSON do Docling (estrutura completa, sem perdas) em <nome>_docling/unidades/.
  - Modo em lote pela linha de comando.

Uso
  python pdf_para_markdown.py                        # interativo
  python pdf_para_markdown.py arquivo.pdf            # um arquivo, todas as páginas
  python pdf_para_markdown.py pasta/ outra.pdf       # vários PDFs, sem perguntas
  python pdf_para_markdown.py doc.pdf -p "10-50" -m nativo -o saida/
  python pdf_para_markdown.py doc.pdf --recomecar    # ignora o progresso salvo

Dependências: docling, torch (com CUDA). pypdfium2 e tqdm já vêm com o docling.

Ajustes em relação ao converter_gpu3.py original (23/10/2026, testados com docling 2.142):
  - Tabelas de páginas escaneadas: do_cell_matching ligado também no OCR (desligado,
    o docling atual devolve a tabela com as células vazias).
  - --sem-figuras chega ao processo do Docling (antes o filho via sempre o padrão).
  - Erro comum do Docling também reinicia o processo (erro de CUDA deixa a GPU
    inutilizável até o processo morrer), e várias páginas seguidas falhando em todas
    as tentativas abortam o PDF sem gravar o trecho atual (ABORTAR_APOS_FALHAS_SEGUIDAS).
  - Página que o Docling descarta em silêncio (PARTIAL_SUCCESS) agora conta como
    falha e passa pelas tentativas alternativas.
  - PDF2MD_FIGURAS=0 no ambiente desliga as figuras sem mexer em SALVAR_FIGURAS
    (num livro de RPG saíam centenas de PNG de arte e de número de página).
    --com-figuras e --sem-figuras vencem a variável.
  - Níveis dos títulos: o Docling marca todo título como "##". Na montagem, se o PDF tem
    marcadores, os títulos seguem o nível deles (NIVEIS_PELOS_MARCADORES). Só mexe na
    montagem: não invalida o progresso, e rodar um PDF já convertido só remonta o .md.
  - Links no sumário do livro (LINKS_NO_SUMARIO, ou PDF2MD_LINKS_SUMARIO no ambiente):
    0 = sem links (padrão), 1 = Obsidian, 2 = GitHub/VS Code. Também só na montagem.
  - Texto de dentro das figuras (RECUPERAR_TEXTO_DAS_FIGURAS, 28/10/2026): a linha que a caixa
    de uma figura engloba fica como filha da figura no Docling e não ia para o Markdown (num
    livro de RPG sumiam parágrafos e títulos de perícia). Na montagem, a prosa e os títulos
    voltam ao lugar deles, a partir do JSON salvo. Também só na montagem.
"""

import argparse
import bisect
import csv
import ctypes
import difflib
import faulthandler
import hashlib
import html
import io
import json
import logging
import multiprocessing as mp
import os
import re
import shutil
import signal
import sys
import time
import warnings
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

# Silencia avisos inofensivos do Hugging Face / transformers que quebram a barra.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")
warnings.filterwarnings("ignore", message=".*symlinks.*")
warnings.filterwarnings("ignore", message=".*unauthenticated requests.*")
warnings.filterwarnings("ignore", message=".*tie_word_embeddings.*")

from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c


# ============================================================
# CONFIGURAÇÃO
# ============================================================

IDIOMAS_OCR = ["en"]              # Documentos em inglês
IMAGES_SCALE = 2.0                # Resolução de renderização (2.0 = ~144 DPI)
NUM_THREADS = 8                   # Ryzen 7 5700X: 8 núcleos físicos

# Lotes na GPU. None = automático pela VRAM: 16 GB -> 32 | 8 GB -> 16 | menos -> 8 | CPU -> 4
LOTE_GPU = None
LOTE_TABELAS = 4                  # TableFormer quase não ganha com lotes maiores

# Retomada: a cada quantas páginas o progresso é salvo em disco
PAGINAS_POR_CHECKPOINT = 32

# Vigilância do Docling: tempo máximo antes de considerar que travou.
# Limite = TEMPO_LIMITE_BASE + TEMPO_LIMITE_POR_PAGINA x páginas do trecho. 0 desativa.
TEMPO_LIMITE_BASE = 900           # segundos (inclui carregar/baixar modelos)
TEMPO_LIMITE_POR_PAGINA = 180     # segundos
ARQUIVO_LOG_CRASH = "pdf2md_crash.log"   # criado na pasta atual só se o Docling cair

# Detecção de página escaneada
MIN_CARACTERES_TEXTO = 30         # Menos texto que isso = página escaneada
FRACAO_TEXTO_INVISIVEL = 0.8      # >= 80% do texto invisível = scan com camada OCR embutida

# Enriquecimentos (mais lentos; baixam modelos extras na 1ª execução)
FORMULAS_EM_LATEX = True
BLOCOS_DE_CODIGO = False

# Saída
SALVAR_FIGURAS = True             # PNGs em <nome>_imagens/ referenciados no Markdown
# PDF2MD_FIGURAS=0 ou 1 no ambiente troca esse padrão sem mexer no código
# (--com-figuras e --sem-figuras vencem a variável)
VARIAVEL_FIGURAS = "PDF2MD_FIGURAS"
NIVEIS_PELOS_MARCADORES = True    # títulos no nível do sumário (marcadores) do PDF, se houver
# Prosa e títulos do livro que o Docling deixou dentro da caixa de uma figura, e que por isso
# sumiam do Markdown, voltam na montagem (seção TEXTO DE DENTRO DAS FIGURAS)
RECUPERAR_TEXTO_DAS_FIGURAS = True
# Links nas entradas da página de sumário do livro para os títulos do .md:
# 0 = sem links · 1 = Obsidian ([[#Título|texto]]) · 2 = GitHub/VS Code ([texto](#titulo))
LINKS_NO_SUMARIO = 0
VARIAVEL_LINKS = "PDF2MD_LINKS_SUMARIO"   # 0, 1 ou 2 no ambiente troca esse padrão
MARCAR_QUEBRA_DE_PAGINA = False   # True insere "<!-- page break -->" entre páginas
MARCADOR_PAGINA = "<!-- page break -->"

VERSAO_CACHE = 3                  # Mude para invalidar todo progresso salvo

NATIVA = "nativa"
ESCANEADA = "escaneada"
MODOS_CLI = {"auto": "auto", "nativo": NATIVA, "escaneado": ESCANEADA}

# Níveis de tentativa quando uma página derruba o Docling:
#   0 = normal (leitor docling-parse) · 1 = leitor alternativo (pypdfium2), mesma qualidade
#   2 = modo seguro (pypdfium2, sem tabelas/figuras/fórmulas) · depois: texto simples do PDF
NIVEL_NORMAL, NIVEL_ALTERNATIVO, NIVEL_SEGURO = 0, 1, 2
TENTATIVAS_TOTAIS = 3
# Depois de tantas páginas que derrubam o leitor padrão no mesmo PDF, o restante do
# PDF passa a usar o leitor alternativo direto (evita reinícios em série). 0 desativa.
TROCAR_LEITOR_APOS = 3
# Páginas seguidas que falham em todas as tentativas antes de abortar o PDF. Falha em série
# costuma ser problema geral (internet no 1º download dos modelos, GPU, disco), não do PDF,
# e gravar essas páginas como "texto simples" faria a retomada nunca refazê-las. 0 desativa.
ABORTAR_APOS_FALHAS_SEGUIDAS = 5

OBS_ALTERNATIVO = "leitor alternativo"
OBS_SEGURO = "modo seguro"
OBS_TEXTO = "texto simples"
OBS_FALHOU = "falhou"
ROTULO_NIVEL = {NIVEL_NORMAL: "", NIVEL_ALTERNATIVO: " (leitor alternativo)",
                NIVEL_SEGURO: " (modo seguro)"}

logging.basicConfig(level=logging.WARNING, format="%(asctime)s - %(levelname)s - %(message)s")
log = logging.getLogger("pdf2md")
log.setLevel(logging.INFO)


# ============================================================
# UTILITÁRIOS
# ============================================================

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


# ============================================================
# PROCESSO DO DOCLING (roda isolado: um crash aqui não derruba o script)
# ============================================================

_ARQ_LOG_CRASH = None  # mantém o arquivo do faulthandler aberto no processo filho


class _Docling:
    """Tudo que toca no torch/Docling. Só é instanciado dentro do processo filho."""

    def __init__(self, lote_inicial):
        import gc
        import torch
        from docling.datamodel.base_models import InputFormat, DocumentStream, ConversionStatus
        from docling.datamodel.pipeline_options import (
            PdfPipelineOptions, AcceleratorOptions, AcceleratorDevice,
            EasyOcrOptions, TableFormerMode,
        )
        from docling.document_converter import DocumentConverter, PdfFormatOption

        try:  # pipeline com lotes por estágio (versões recentes)
            from docling.datamodel.pipeline_options import ThreadedPdfPipelineOptions as Opcoes
        except ImportError:
            Opcoes = PdfPipelineOptions
        try:
            from docling.datamodel.settings import settings as docling_settings
        except ImportError:
            docling_settings = None
        try:
            from docling_core.types.doc import ImageRefMode
        except ImportError:
            ImageRefMode = None
        try:  # leitor de PDF alternativo, usado quando o docling-parse cai numa página
            from docling.backend.pypdfium2_backend import PyPdfiumDocumentBackend
        except ImportError:
            PyPdfiumDocumentBackend = None
        try:
            from transformers.utils import logging as hf_logging
            hf_logging.set_verbosity_error()
            hf_logging.disable_progress_bar()
        except ImportError:
            pass
        for nome in ("huggingface_hub", "transformers", "easyocr"):
            logging.getLogger(nome).setLevel(logging.ERROR)

        self.d = SimpleNamespace(
            gc=gc, torch=torch, InputFormat=InputFormat, DocumentStream=DocumentStream,
            ConversionStatus=ConversionStatus, AcceleratorOptions=AcceleratorOptions,
            AcceleratorDevice=AcceleratorDevice, EasyOcrOptions=EasyOcrOptions,
            TableFormerMode=TableFormerMode, DocumentConverter=DocumentConverter,
            PdfFormatOption=PdfFormatOption, Opcoes=Opcoes, settings=docling_settings,
            ImageRefMode=ImageRefMode, BackendAlternativo=PyPdfiumDocumentBackend,
        )

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            vram_gb = props.total_memory / 1024**3
            auto = 32 if vram_gb >= 15 else 16 if vram_gb >= 7 else 8
            self.dispositivo = AcceleratorDevice.CUDA
            self.lote = lote_inicial or auto
            self.desc = f"🚀 GPU: {props.name} ({vram_gb:.0f} GB VRAM) — lote de {self.lote} páginas"
        else:
            self.dispositivo = AcceleratorDevice.CPU
            self.lote = lote_inicial or 4
            self.desc = ("⚠️  CUDA não detectado. Rodando em CPU (bem mais lento).\n"
                         f"   Confira se o PyTorch é a versão com CUDA: torch.version.cuda = "
                         f"{torch.version.cuda}")

        self.conversor = None
        self.chave = None
        self.pdfs = {}

    # ---------- infraestrutura ----------

    def liberar_vram(self):
        self.d.gc.collect()
        if self.d.torch.cuda.is_available():
            self.d.torch.cuda.empty_cache()

    def pdf(self, caminho):
        if caminho not in self.pdfs:
            for antigo in self.pdfs.values():
                antigo.close()
            self.pdfs = {caminho: pdfium.PdfDocument(caminho)}
        return self.pdfs[caminho]

    def fechar(self):
        for p in self.pdfs.values():
            p.close()
        self.pdfs = {}

    def obter_conversor(self, tipo, nivel, lote):
        chave = (tipo, nivel, lote)
        if self.chave != chave:
            self.conversor = None
            self.liberar_vram()
            self.conversor = self.criar_conversor(tipo == ESCANEADA, lote, nivel)
            self.chave = chave
        return self.conversor

    def criar_conversor(self, forcar_ocr, lote, nivel):
        d = self.d
        seguro = nivel >= NIVEL_SEGURO
        opts = d.Opcoes()
        opts.images_scale = 1.0 if seguro else IMAGES_SCALE

        for campo, valor in (("ocr_batch_size", lote),
                             ("layout_batch_size", lote),
                             ("table_batch_size", min(LOTE_TABELAS, lote))):
            if hasattr(opts, campo):
                setattr(opts, campo, valor)
        if d.settings is not None:
            try:
                d.settings.perf.page_batch_size = lote
            except AttributeError:
                pass

        if seguro:
            # Modo seguro: só o essencial. Página nativa = texto do PDF sem OCR;
            # escaneada = OCR. Sem tabelas, fórmulas, código nem figuras.
            opts.do_ocr = forcar_ocr
            opts.ocr_options = d.EasyOcrOptions(lang=IDIOMAS_OCR, force_full_page_ocr=forcar_ocr)
            opts.do_table_structure = False
            opts.do_formula_enrichment = False
            opts.do_code_enrichment = False
            opts.generate_picture_images = False
        else:
            opts.do_ocr = True
            opts.ocr_options = d.EasyOcrOptions(lang=IDIOMAS_OCR, force_full_page_ocr=forcar_ocr)
            opts.do_table_structure = True
            opts.table_structure_options.mode = d.TableFormerMode.ACCURATE
            # Ligado também com OCR forçado: desligado, o docling atual esvazia as células
            opts.table_structure_options.do_cell_matching = True
            opts.do_formula_enrichment = FORMULAS_EM_LATEX
            opts.do_code_enrichment = BLOCOS_DE_CODIGO
            opts.generate_picture_images = SALVAR_FIGURAS

        opts.accelerator_options = d.AcceleratorOptions(num_threads=NUM_THREADS,
                                                        device=self.dispositivo)
        formato = d.PdfFormatOption(pipeline_options=opts)
        if nivel >= NIVEL_ALTERNATIVO and d.BackendAlternativo is not None:
            formato = d.PdfFormatOption(pipeline_options=opts, backend=d.BackendAlternativo)
        return d.DocumentConverter(format_options={d.InputFormat.PDF: formato})

    # ---------- conversão ----------

    def extrair_paginas(self, pdf, paginas):
        novo = pdfium.PdfDocument.new()
        try:
            novo.import_pages(pdf, [p - 1 for p in paginas])
            buffer = io.BytesIO()
            novo.save(buffer)
        finally:
            novo.close()
        buffer.seek(0)
        return buffer

    def converter(self, pdf, tipo, pags, nivel, pasta_unidades, pasta_imgs, nome_base):
        """Converte e grava o JSON. Retorna (markdown, qualidade, lote_atual)."""
        d = self.d
        documento = self.pdf(pdf)
        seguro = nivel >= NIVEL_SEGURO
        lote = self.lote if nivel == NIVEL_NORMAL else min(self.lote, max(1, len(pags)))

        while True:
            conversor = self.obter_conversor(tipo, nivel, lote)
            stream = d.DocumentStream(name=f"{nome_base}.pdf",
                                      stream=self.extrair_paginas(documento, pags))
            try:
                result = conversor.convert(stream, raises_on_error=False)
            except (RuntimeError, d.torch.cuda.OutOfMemoryError) as e:
                if erro_de_memoria(e) and lote > 1:
                    lote = self.reduzir_lote(lote, nivel)
                    continue
                raise
            erros = [getattr(e, "error_message", str(e)) for e in (result.errors or [])]
            if any(erro_de_memoria(m) for m in erros) and lote > 1:
                lote = self.reduzir_lote(lote, nivel)
                continue
            break

        if result.status not in (d.ConversionStatus.SUCCESS, d.ConversionStatus.PARTIAL_SUCCESS):
            raise RuntimeError(f"Docling devolveu {result.status}: " + "; ".join(erros)[:300])
        # Página que falha dentro do Docling some de result.pages e o status vira
        # PARTIAL_SUCCESS: trata como falha para isolar e refazer essas páginas.
        processadas = getattr(result, "pages", None)
        if processadas is not None and len(processadas) < len(pags):
            raise RuntimeError(f"Docling descartou {len(pags) - len(processadas)} de {len(pags)} "
                               f"página(s): " + "; ".join(erros)[:300])
        if result.status == d.ConversionStatus.PARTIAL_SUCCESS:
            log.warning(f"Conversão parcial nas páginas {resumir_intervalos(pags)}: "
                        + "; ".join(erros)[:200])

        doc = result.document
        pasta_imgs = Path(pasta_imgs)
        figuras = [] if seguro else self.salvar_figuras(doc, pags, pasta_imgs)
        md = self.exportar_markdown(doc)

        # JSON: a referência da figura precisa ser um Path de verdade para serializar
        for pic in figuras:
            pic.image.uri = Path(str(pic.image.uri))
        try:
            arq_json = Path(pasta_unidades) / f"{id_unidade(tipo, pags)}.json"
            gravar_atomico(arq_json, json.dumps(doc.export_to_dict(), ensure_ascii=False, default=str))
        except Exception as e:
            log.warning(f"JSON não salvo para as páginas {resumir_intervalos(pags)}: {e}")

        qualidade = self.extrair_qualidade(result, pags)
        if nivel > NIVEL_NORMAL:
            for p in pags:
                qualidade.setdefault(p, {})["obs"] = OBS_SEGURO if seguro else OBS_ALTERNATIVO
        return md, qualidade, self.lote

    def reduzir_lote(self, lote, nivel):
        novo = max(1, lote // 2)
        if nivel == NIVEL_NORMAL:
            self.lote = novo
        log.warning(f"VRAM esgotada — refazendo com lote de {novo} páginas")
        self.chave = None  # força recriar o conversor
        return novo

    def salvar_figuras(self, doc, pags, pasta_imgs):
        """Salva cada figura como PNG e aponta a referência do Markdown para o arquivo."""
        if not SALVAR_FIGURAS or self.d.ImageRefMode is None:
            return []
        salvas, contagem = [], {}
        for pic in getattr(doc, "pictures", []):
            try:
                img = pic.get_image(doc)
                if img is None or pic.image is None:
                    continue
                pag_rel = pic.prov[0].page_no if pic.prov else 1
                pag = pags[pag_rel - 1] if 1 <= pag_rel <= len(pags) else pags[0]
                contagem[pag] = contagem.get(pag, 0) + 1
                nome = f"p{pag:05d}_{contagem[pag]:02d}.png"
                pasta_imgs.mkdir(parents=True, exist_ok=True)
                img.save(pasta_imgs / nome)
                pic.image.uri = PurePosixPath(pasta_imgs.name) / nome
                salvas.append(pic)
            except Exception as e:
                log.warning(f"Figura não salva (pág. {pags[0]}+): {e}")
        return salvas

    def exportar_markdown(self, doc):
        kwargs = {}
        if MARCAR_QUEBRA_DE_PAGINA:
            kwargs["page_break_placeholder"] = MARCADOR_PAGINA
        modo = self.d.ImageRefMode
        if modo is not None:
            kwargs["image_mode"] = modo.REFERENCED if SALVAR_FIGURAS else modo.PLACEHOLDER
        return doc.export_to_markdown(**kwargs)

    @staticmethod
    def extrair_qualidade(result, pags):
        """Notas de confiança por página (Docling recente). Retorna {pagina_original: {...}}."""
        paginas_conf = getattr(getattr(result, "confidence", None), "pages", None) or {}
        if not paginas_conf:
            return {}
        chaves = [int(k) for k in paginas_conf]
        base = 0 if min(chaves) == 0 else 1

        def numero(sc, nome):
            try:
                v = float(getattr(sc, nome))
            except (TypeError, ValueError, AttributeError):
                return None
            return None if v != v else round(v, 3)

        def nota(sc, nome):
            v = getattr(sc, nome, None)
            v = getattr(v, "value", v)
            return str(v).lower() if v is not None else ""

        saida = {}
        for k, sc in paginas_conf.items():
            idx = int(k) - base
            if not 0 <= idx < len(pags):
                continue
            saida[pags[idx]] = {
                "nota": nota(sc, "mean_grade"),
                "pior": nota(sc, "low_grade"),
                "media": numero(sc, "mean_score"),
                "ocr": numero(sc, "ocr_score"),
                "layout": numero(sc, "layout_score"),
                "tabelas": numero(sc, "table_score"),
                "texto": numero(sc, "parse_score"),
            }
        return saida


def _processo_docling(conn, lote_inicial, caminho_log, salvar_figuras):
    """Ponto de entrada do processo filho."""
    global _ARQ_LOG_CRASH, SALVAR_FIGURAS
    # Com "spawn" o filho reimporta o módulo e veria o padrão, não o --sem-figuras
    SALVAR_FIGURAS = salvar_figuras
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # o Ctrl+C é tratado pelo processo principal
    except (ValueError, OSError):
        pass
    try:
        _ARQ_LOG_CRASH = open(caminho_log, "a", encoding="utf-8")
        faulthandler.enable(file=_ARQ_LOG_CRASH, all_threads=True)
    except OSError:
        _ARQ_LOG_CRASH = None

    try:
        motor = _Docling(lote_inicial)
    except Exception as e:
        conn.send(("falha_inicio", f"{type(e).__name__}: {e}"))
        return
    conn.send(("pronto", {"desc": motor.desc, "lote": motor.lote}))

    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break
        if msg[0] == "sair":
            break
        if msg[0] != "converter":
            continue
        job = msg[1]
        if _ARQ_LOG_CRASH:
            _ARQ_LOG_CRASH.write(f"[{agora()}] início: {Path(job['pdf']).name} "
                                 f"pág. {resumir_intervalos(job['pags'])}"
                                 f"{ROTULO_NIVEL[job['nivel']]}\n")
            _ARQ_LOG_CRASH.flush()
        try:
            conn.send(("ok",) + motor.converter(**job))
        except Exception as e:
            conn.send(("erro", f"{type(e).__name__}: {e}"[:400]))
    motor.fechar()


# ============================================================
# VIGIA DO PROCESSO (lado do script principal)
# ============================================================

class DoclingCaiu(Exception):
    pass


def descrever_saida(codigo):
    if codigo is None:
        return "o processo do Docling sumiu"
    conhecidos = {
        0xC0000005: "violação de acesso (0xC0000005)",
        0xC00000FD: "estouro de pilha (0xC00000FD)",
        0xC0000409: "falha interna de buffer (0xC0000409)",
        0xC0000017: "memória insuficiente (0xC0000017)",
        0xC0000374: "corrupção de memória (0xC0000374)",
        0xE06D7363: "exceção C++ não tratada (0xE06D7363)",
    }
    u = codigo & 0xFFFFFFFF
    if u in conhecidos:
        return conhecidos[u]
    if codigo < 0:
        return f"encerrado pelo sinal {-codigo}"
    return f"código de saída {codigo} (0x{u:08X})"


class Vigia:
    """Mantém o Docling num processo filho e o reinicia se ele cair ou travar."""

    def __init__(self, lote=None):
        self.lote = lote
        self.proc = None
        self.conn = None
        self.info = None
        self.quedas = 0
        self.log = Path.cwd() / ARQUIVO_LOG_CRASH
        self.gpu_mostrada = False

    def iniciar(self):
        contexto = mp.get_context("spawn")
        self.conn, filho = contexto.Pipe()
        self.proc = contexto.Process(target=_processo_docling,
                                     args=(filho, self.lote, str(self.log), SALVAR_FIGURAS),
                                     daemon=True)
        self.proc.start()
        filho.close()
        self.info = None

    def pronto(self):
        if self.proc is None:
            self.iniciar()
        if self.info is None:
            try:
                r = self._esperar(TEMPO_LIMITE_BASE or None)
            except DoclingCaiu as e:
                raise RuntimeError(f"O Docling não conseguiu iniciar: {e}") from e
            if r[0] == "falha_inicio":
                raise RuntimeError(f"O Docling não conseguiu iniciar: {r[1]}")
            self.info = r[1]
            self.lote = self.info["lote"]
        return self.info

    def mostrar_gpu(self):
        if self.info is None:
            print("⏳ Carregando o Docling...")
        info = self.pronto()
        if not self.gpu_mostrada:
            print(info["desc"])
            self.gpu_mostrada = True

    def converter(self, **job):
        self.pronto()
        self.conn.send(("converter", job))
        limite = None
        if TEMPO_LIMITE_POR_PAGINA:
            limite = TEMPO_LIMITE_BASE + TEMPO_LIMITE_POR_PAGINA * len(job["pags"])
        r = self._esperar(limite)
        if r[0] == "ok":
            self.lote = r[3]
        return r

    def _esperar(self, limite):
        fim = time.time() + limite if limite else None
        while True:
            if self.conn.poll(0.5):
                try:
                    return self.conn.recv()
                except (EOFError, OSError):
                    break
            if not self.proc.is_alive():
                if self.conn.poll(0):
                    try:
                        return self.conn.recv()
                    except (EOFError, OSError):
                        pass
                break
            if fim and time.time() > fim:
                self.parar()
                raise DoclingCaiu("travou (tempo limite esgotado)")
        self.proc.join(5)
        codigo = self.proc.exitcode
        self.parar()
        raise DoclingCaiu(descrever_saida(codigo))

    def registrar_queda(self, nome_pdf, pags, motivo):
        self.quedas += 1
        try:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(f"[{agora()}] ❌ o Docling caiu: {nome_pdf} pág. "
                        f"{resumir_intervalos(pags)} — {motivo}\n\n")
        except OSError:
            pass

    def reiniciar(self):
        self.parar()
        self.iniciar()

    def parar(self):
        if self.proc is None:
            return
        if self.proc.is_alive():
            self.proc.kill()
        self.proc.join(10)
        try:
            self.conn.close()
        except OSError:
            pass
        self.proc = None
        self.info = None

    def encerrar(self, rapido=False):
        if not rapido and self.proc is not None and self.proc.is_alive():
            try:
                self.conn.send(("sair",))
                self.proc.join(15)
            except (OSError, ValueError):
                pass
        self.parar()
        if self.quedas == 0:  # log só interessa se algo caiu
            try:
                self.log.unlink()
            except OSError:
                pass


# ============================================================
# CLASSIFICAÇÃO DAS PÁGINAS
# ============================================================

TEXTO_INVISIVEL = getattr(pdfium_c, "FPDF_TEXTRENDERMODE_INVISIBLE", 3)


def classificar_pagina(pdf, indice):
    """
    NATIVA: tem texto visível -> usa o texto exato do PDF.
    ESCANEADA: quase sem texto, ou com texto majoritariamente invisível
               (camada de OCR que scanners colocam por baixo da imagem).
    """
    page = pdf[indice]
    try:
        textpage = page.get_textpage()
        try:
            texto = textpage.get_text_bounded() or ""
        finally:
            textpage.close()

        if len("".join(texto.split())) < MIN_CARACTERES_TEXTO:
            return ESCANEADA

        total = invisiveis = 0
        for obj in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_TEXT,)):
            total += 1
            if pdfium_c.FPDFTextObj_GetTextRenderMode(obj.raw) == TEXTO_INVISIVEL:
                invisiveis += 1

        if total and invisiveis / total >= FRACAO_TEXTO_INVISIVEL:
            return ESCANEADA
        return NATIVA

    except Exception as e:
        log.warning(f"Falha ao classificar a página {indice + 1} ({e}); tratando como nativa.")
        return NATIVA
    finally:
        page.close()


def montar_unidades(paginas, tipos):
    """Páginas consecutivas do mesmo tipo, com no máximo PAGINAS_POR_CHECKPOINT páginas."""
    unidades = []
    for p in paginas:
        if (unidades and unidades[-1][0] == tipos[p]
                and len(unidades[-1][1]) < PAGINAS_POR_CHECKPOINT):
            unidades[-1][1].append(p)
        else:
            unidades.append((tipos[p], [p]))
    return unidades


def texto_simples(pdf, pag, tipo):
    """Último recurso quando o Docling não converte a página nem em modo seguro."""
    if tipo == NATIVA:
        page = pdf[pag - 1]
        try:
            textpage = page.get_textpage()
            try:
                texto = textpage.get_text_bounded() or ""
            finally:
                textpage.close()
        finally:
            page.close()
        texto = re.sub(r"\n{3,}", "\n\n", texto.replace("\r\n", "\n").replace("\r", "\n")).strip()
        if texto:
            return (f"<!-- página {pag}: texto simples, sem formatação "
                    f"(o Docling falhou nesta página) -->\n\n{texto}"), OBS_TEXTO
    return f"<!-- ERRO: página {pag} não convertida (o Docling falhou nesta página) -->", OBS_FALHOU


# ============================================================
# CACHE / RETOMADA
# ============================================================

def arquivos_unidade(ctx, tipo, pags):
    base = ctx.pasta_unidades / id_unidade(tipo, pags)
    return SimpleNamespace(
        md=base.with_name(base.name + ".md"),           # existe = unidade concluída
        qualidade=base.with_name(base.name + ".qualidade.json"),
        json=base.with_name(base.name + ".json"),       # DoclingDocument completo
    )


def unidade_pronta(ctx, tipo, pags):
    """
    Pronta = o .md existe. Exceção: páginas que ficaram só com texto simples ou
    falharam numa versão do script com menos tentativas são refeitas.
    """
    arq = arquivos_unidade(ctx, tipo, pags)
    if not arq.md.exists():
        return False
    try:
        qualidade = json.loads(arq.qualidade.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    for dados in qualidade.values():
        if (dados.get("obs") in (OBS_TEXTO, OBS_FALHOU)
                and dados.get("tentativas", 0) < TENTATIVAS_TOTAIS):
            return False
    return True


def configuracao_atual(caminho_pdf):
    st = os.stat(caminho_pdf)
    return {
        "versao": VERSAO_CACHE,
        "pdf_tamanho": st.st_size,
        "pdf_modificado": int(st.st_mtime),
        "ocr": IDIOMAS_OCR,
        "escala": IMAGES_SCALE,
        "formulas": FORMULAS_EM_LATEX,
        "codigo": BLOCOS_DE_CODIGO,
        "figuras": SALVAR_FIGURAS,
        "quebra_pagina": MARCAR_QUEBRA_DE_PAGINA,
        "invisivel": FRACAO_TEXTO_INVISIVEL,
        "min_caracteres": MIN_CARACTERES_TEXTO,
    }


def limpar_cache(ctx):
    shutil.rmtree(ctx.pasta_unidades, ignore_errors=True)
    shutil.rmtree(ctx.pasta_imgs, ignore_errors=True)


def preparar_cache(ctx, cfg, recomecar):
    manifesto = ctx.pasta_cache / "manifesto.json"
    antigo = None
    if manifesto.exists():
        try:
            antigo = json.loads(manifesto.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            antigo = None

    if recomecar:
        limpar_cache(ctx)
    elif antigo is not None and antigo != cfg:
        print("♻️  O PDF ou as configurações mudaram desde a última execução — recomeçando do zero.")
        limpar_cache(ctx)

    ctx.pasta_unidades.mkdir(parents=True, exist_ok=True)
    gravar_atomico(manifesto, json.dumps(cfg, indent=2))


# ============================================================
# CONVERSÃO COM ISOLAMENTO DE PÁGINAS PROBLEMÁTICAS
# ============================================================

def converter_trecho(vigia, ctx, tipo, pags, barra, nivel=NIVEL_NORMAL, avisar=True):
    """
    Converte as páginas no processo do Docling. Se ele cair, travar ou falhar,
    divide o trecho ao meio até achar a página culpada. Essa página é refeita com
    o leitor de PDF alternativo, depois em modo seguro e, por último, vira o
    texto simples do PDF.
    Retorna (lista de markdowns na ordem, {pagina: qualidade}).
    """
    rotulo = "nativas" if tipo == NATIVA else "escaneadas"
    barra.set_description(f"{ctx.prefixo}Convertendo {rotulo}")
    barra.set_postfix_str(f"pág. {resumir_intervalos(pags)}{ROTULO_NIVEL[nivel]}", refresh=True)
    try:
        r = vigia.converter(pdf=str(ctx.caminho_pdf), tipo=tipo, pags=pags, nivel=nivel,
                            pasta_unidades=str(ctx.pasta_unidades), pasta_imgs=str(ctx.pasta_imgs),
                            nome_base=ctx.nome_base)
        if r[0] == "ok":
            ctx.falhas_seguidas = 0
            barra.update(len(pags))
            return [r[1]], r[2]
        # Uma exceção pode deixar a GPU inutilizável até o processo morrer (ex.: erro de
        # CUDA), e aí toda página seguinte falharia. Processo novo para a próxima tentativa.
        motivo = r[1]
        barra.set_description(f"{ctx.prefixo}Reiniciando o Docling")
        vigia.reiniciar()
    except DoclingCaiu as e:
        motivo = f"o Docling caiu: {e}"
        vigia.registrar_queda(ctx.caminho_pdf.name, pags, str(e))
        barra.set_description(f"{ctx.prefixo}Reiniciando o Docling")
        vigia.reiniciar()

    if len(pags) > 1:
        if avisar:
            barra.write(f"   ⚠️  Páginas {resumir_intervalos(pags)}: {motivo} — "
                        f"isolando a página problemática")
        meio = len(pags) // 2
        md_a, q_a = converter_trecho(vigia, ctx, tipo, pags[:meio], barra, nivel, avisar=False)
        md_b, q_b = converter_trecho(vigia, ctx, tipo, pags[meio:], barra, nivel, avisar=False)
        return md_a + md_b, {**q_a, **q_b}

    pag = pags[0]
    if nivel == NIVEL_NORMAL:
        ctx.paginas_problema += 1
        barra.write(f"   🔁 Página {pag}: {motivo} — tentando com o leitor de PDF alternativo")
        return converter_trecho(vigia, ctx, tipo, pags, barra, NIVEL_ALTERNATIVO, avisar=False)
    if nivel == NIVEL_ALTERNATIVO:
        barra.write(f"   🛟 Página {pag}: {motivo} — tentando em modo seguro")
        return converter_trecho(vigia, ctx, tipo, pags, barra, NIVEL_SEGURO, avisar=False)

    texto, obs = texto_simples(ctx.pdf, pag, tipo)
    barra.write(f"   ❌ Página {pag}: falhou também em modo seguro — "
                f"{'usando o texto simples do PDF' if obs == OBS_TEXTO else 'página marcada como erro'}")
    barra.update(1)
    ctx.falhas_seguidas += 1
    if ABORTAR_APOS_FALHAS_SEGUIDAS and ctx.falhas_seguidas >= ABORTAR_APOS_FALHAS_SEGUIDAS:
        raise RuntimeError(
            f"{ctx.falhas_seguidas} páginas seguidas falharam em todas as tentativas — parece "
            f"problema geral (internet no 1º download dos modelos, GPU, disco), não do PDF. "
            f"O trecho atual não foi gravado; resolva e rode de novo. Se o PDF tiver mesmo "
            f"tantas páginas quebradas, use ABORTAR_APOS_FALHAS_SEGUIDAS = 0.")
    return [texto], {pag: {"obs": obs, "tentativas": TENTATIVAS_TOTAIS}}


def converter_tipo(vigia, tipo, pendentes, ctx, barra):
    for pags in pendentes:
        if (ctx.nivel_base == NIVEL_NORMAL and TROCAR_LEITOR_APOS
                and ctx.paginas_problema >= TROCAR_LEITOR_APOS):
            ctx.nivel_base = NIVEL_ALTERNATIVO
            barra.write(f"   🔁 O leitor padrão caiu em {ctx.paginas_problema} páginas deste PDF — "
                        f"usando o leitor alternativo no restante")
        mds, qualidade = converter_trecho(vigia, ctx, tipo, pags, barra, ctx.nivel_base)
        arq = arquivos_unidade(ctx, tipo, pags)
        gravar_atomico(arq.qualidade, json.dumps({str(k): v for k, v in qualidade.items()}))
        gravar_atomico(arq.md, separador_md().join(m.strip() for m in mds))  # marca como pronta


# ============================================================
# RELATÓRIO DE QUALIDADE
# ============================================================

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


# ============================================================
# TEXTO DE DENTRO DAS FIGURAS
# ============================================================
# Quando a caixa de uma figura engloba linhas do texto em volta (a arte invade a coluna), o
# Docling guarda essas linhas como filhas da figura, e o Markdown não as exporta. No Core
# Rulebook sumiam pedaços de parágrafo (págs. 414, 416, 417 e 446) e títulos de perícia como
# "Heal (Wis)", cujo ícone virou figura. Na montagem, com RECUPERAR_TEXTO_DAS_FIGURAS, volta o
# que é texto do livro:
#   - prosa: linhas seguidas da mesma coluna com pelo menos uma longa (PROSA_MIN_CARACTERES e
#     PROSA_MIN_PALAVRAS). Rótulo de arte, nome de item e número de página são curtos;
#   - título: o que o Docling marcou como título (section_header).
# Legenda e rótulo curto ficam de fora. O bloco entra logo depois do item mais perto acima dele
# na mesma coluna ou, se ele abre a coluna, logo antes do mais perto abaixo. Continuação de
# parágrafo (começa em minúscula, ou o parágrafo de cima é longo e não fecha a frase) é emendada
# nele. O que já está no .md, na mesma página, não entra de novo, nem linha por linha. Nada é
# reconvertido: tudo sai do JSON salvo de cada trecho.

ROTULOS_DE_PROSA = {"text", "paragraph", "list_item"}
ROTULOS_DE_TITULO = {"section_header", "title"}
PROSA_MIN_CARACTERES = 40         # um bloco é prosa se tem uma linha com tantos caracteres...
PROSA_MIN_PALAVRAS = 6            # ...e tantas palavras (o maior rótulo do Core Rulebook tem 29)
FOLGA_LINHA_CURTA = 10            # pt antes da margem direita do bloco: a linha fecha o parágrafo
FOLGA_VERTICAL = 3                # pt de sobreposição tolerados com o item acima ou abaixo do bloco
FIM_DE_FRASE = re.compile(r"[.!?:][\"'’”)\]]*$")
# Bloco em maiúscula emenda no parágrafo de cima sem ponto final só se esse parágrafo é longo:
# "Each additional" + "Medium character..." sim; "Aura faint abjuration; CL 3rd" (estatística) não
EMENDA_MIN_CARACTERES = 80
LINHA_REPETIDA_MIN = 30           # linha da figura com chave deste tamanho que já está no .md da página sai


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


def emendar(a, b):
    """Junta dois pedaços do mesmo parágrafo como o Docling junta as linhas: o soft hyphen do
    fim some, o hífen antes de minúscula também ("dun-" + "geon"); senão, com espaço."""
    if a.endswith("\xad"):
        return a[:-1] + b
    if a.endswith("-") and a[-2:-1].isalpha() and b[:1].islower():
        return a[:-1] + b
    return f"{a} {b}"


def paragrafos_do_bloco(linhas):
    """Junta as linhas (texto, caixa, rótulo) em parágrafos. Linha curta (acaba antes da margem
    direita do bloco) que fecha a frase fecha também o parágrafo. Item de lista abre um parágrafo
    próprio, com "- " na frente, como o Docling escreve."""
    direita = max(caixa[2] for _, caixa, _ in linhas)
    paragrafos, atual = [], ""
    for texto, caixa, rotulo in linhas:
        if rotulo == "list_item":
            if atual:
                paragrafos.append(atual)
            atual = f"- {texto}"
        else:
            atual = emendar(atual, texto) if atual else texto
        if caixa[2] < direita - FOLGA_LINHA_CURTA and FIM_DE_FRASE.search(texto):
            paragrafos.append(atual)
            atual = ""
    if atual:
        paragrafos.append(atual)
    return paragrafos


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


def escapar_md(texto):
    """O mesmo escape que o Docling aplica ao texto do Markdown: "_" e as entidades & < >."""
    return html.escape(re.sub(r"(?<!\\)_", r"\\_", texto), quote=False)


def paragrafo_simples(linha):
    """Linha de parágrafo comum do .md: não é título, tabela, lista, figura, fórmula nem código."""
    return (bool(linha.strip()) and not MARCA_DE_LISTA.match(linha)
            and not linha.startswith(("#", "|", "<!--", "![", "$$", "```", "~~~")))


def posicao_no_md(linha, texto, corte):
    """Onde começa, na linha do .md do item, o pedaço texto[corte:]; None se não achou um lugar
    só. O corte precisa cair depois de um espaço: quando o Docling tira o hífen ao emendar os
    pedaços ("pad-" + "locks"), o charspan fica adiantado e apontaria para o meio de uma palavra.
    Link no .md ([texto](url)) não é cortado."""
    if not 0 < corte <= len(texto) or not texto[corte - 1].isspace() or "](" in linha:
        return None
    pedaco = escapar_md(" ".join(texto[corte:].split()))[:40]
    if len(pedaco) < 10:
        return None
    pos = linha.find(pedaco)
    return pos if pos > 0 and linha.find(pedaco, pos + 1) < 0 else None


def fim_do_bloco_md(linhas, i):
    """Última linha do bloco do .md que começa na linha i: tabela e código ocupam várias."""
    if linhas[i].startswith("|"):
        while i + 1 < len(linhas) and linhas[i + 1].startswith("|"):
            i += 1
        return i
    c = CERCA_DE_CODIGO.match(linhas[i])
    if c:
        cerca = c.group(1)
        for j in range(i + 1, len(linhas)):
            fecho = linhas[j].strip()
            if fecho and set(fecho) == {cerca[0]} and len(fecho) >= len(cerca):
                return j
        return len(linhas) - 1
    return i


def linhas_novas(linhas, ja):
    """As linhas (texto, caixa, rótulo) do bloco que ainda não estão no .md. ja são as chaves das
    linhas do .md da página, emendadas. Linha curta conta junto com a vizinha, para não sobrar o
    fim de um parágrafo que já está lá."""
    chaves = [chave_texto(linha[0]) for linha in linhas]

    def esta(i):
        if len(chaves[i]) >= LINHA_REPETIDA_MIN:
            return chaves[i] in ja
        return any(0 <= a and b < len(chaves) and len(chaves[a] + chaves[b]) >= LINHA_REPETIDA_MIN
                   and chaves[a] + chaves[b] in ja for a, b in ((i - 1, i), (i, i + 1)))

    return [linha for i, linha in enumerate(linhas) if not esta(i)]


def recuperar_texto_das_figuras(ctx, unidades, partes):
    """Etapa da montagem: põe no .md de cada trecho a prosa e os títulos de dentro das figuras.
    Guarda em ctx.itens os itens de cada trecho como ficaram no .md, para a etapa dos títulos
    alinhar as linhas com os mesmos itens."""
    ctx.itens = {}
    novas, contagem, paginas = [], Counter(), set()
    for (tipo, pags), texto in zip(unidades, partes):
        itens = itens_da_unidade(ctx, tipo, pags, com_figuras=True)
        base = [item for item in itens if not item.recuperado]
        # Nada a recuperar, ou trecho não convertido (a parte é só o aviso de erro)
        if len(base) == len(itens) or not arquivos_unidade(ctx, tipo, pags).md.exists():
            ctx.itens[(tipo, tuple(pags))] = base
            novas.append(texto)
            continue
        linhas = texto.split("\n")
        pagina_da_linha, linha_de = alinhar_linhas(linhas, base, pags[0])
        linha_do = {id(item): linha for item, linha in zip(base, linha_de)}
        chaves = [chave_texto(re.sub(r"^#+\s+", "", MARCA_DE_LISTA.sub("", linha))) for linha in linhas]
        da_pagina = defaultdict(str)  # chaves das linhas do .md de cada página, emendadas
        for i, chave in enumerate(chaves):
            da_pagina[pagina_da_linha[i]] += chave

        def casado(j):
            return not itens[j].recuperado and linha_do[id(itens[j])] is not None

        # Cada linha do .md sai assim: os blocos de antes dela; a linha, com as emendas (cortada
        # onde começa o pedaço seguinte do item, se um bloco entra no meio dele); os blocos do
        # corte; o resto da linha; os blocos de depois
        antes, meio, depois = defaultdict(list), defaultdict(list), defaultdict(list)
        emendas, cortes = defaultdict(list), {}
        ficam = []
        for k, item in enumerate(itens):
            r = item.recuperado
            anterior = ficam[-1] if ficam else None
            if not r:
                ficam.append(item)
                continue
            # O que já está no .md da página (outro caminho de exportação, ou o texto também está
            # no corpo) não entra de novo: o título inteiro, a prosa linha por linha
            if r.titulo:
                restam = [] if any(c == item.chave and pagina_da_linha[i] == item.pagina
                                   for i, c in enumerate(chaves)) else r.linhas
            else:
                restam = linhas_novas(r.linhas, da_pagina[item.pagina])
                contagem["linhas_repetidas"] += len(r.linhas) - len(restam) if restam else 0
            if not restam:
                contagem["repetidos"] += 1
                continue
            ficam.append(item)
            paginas.add(item.pagina)
            contagem["titulos" if r.titulo else "prosa"] += 1
            crus = [restam[0][0]] if r.titulo else paragrafos_do_bloco(restam)
            paragrafos = [f"## {escapar_md(p)}" if r.titulo else escapar_md(p) for p in crus]
            j = next((j for j in range(k - 1, -1, -1) if casado(j)), None)
            if j is None:
                j = next((j for j in range(k + 1, len(itens)) if casado(j)), None)
                (antes[linha_do[id(itens[j])]] if j is not None else depois[len(linhas) - 1]).extend(paragrafos)
                continue
            fim = fim_do_bloco_md(linhas, linha_do[id(itens[j])])
            colado = anterior is itens[j]  # logo depois do item, sem outro bloco no meio: pode emendar nele
            cabeca, destino = linhas[fim], depois[fim]
            if r.corte is not None:
                if colado and fim not in cortes and paragrafo_simples(cabeca):
                    pos = posicao_no_md(cabeca, itens[j].texto, r.corte)
                    if pos is not None:
                        cortes[fim] = (pos, r.corte)
                if fim in cortes and cortes[fim][1] == r.corte:  # o mesmo corte serve a vários blocos
                    cabeca, destino = cabeca[:cortes[fim][0]].rstrip(), meio[fim]
                else:  # o bloco vai depois do item inteiro, e a emenda ficaria fora do lugar
                    contagem["aproximados"] += 1
                    colado = False
            continua = crus[0][:1].islower() or (not FIM_DE_FRASE.search(cabeca.rstrip())
                                                 and len(cabeca) >= EMENDA_MIN_CARACTERES)
            if colado and not r.titulo and not crus[0].startswith("- ") and paragrafo_simples(cabeca) and continua:
                emendas[fim].append(paragrafos.pop(0))
                contagem["emendados"] += 1
            destino.extend(paragrafos)

        saida = []
        for i, linha in enumerate(linhas):
            for bloco in antes[i]:
                saida += [bloco, ""]
            cabeca, resto = (linha[:cortes[i][0]].rstrip(), linha[cortes[i][0]:]) if i in cortes else (linha, None)
            for pedaco in emendas[i]:
                cabeca = emendar(cabeca.rstrip(), pedaco)
            saida.append(cabeca)
            for bloco in meio[i]:
                saida += ["", bloco]
            if resto is not None:
                saida += ["", resto]
            for bloco in depois[i]:
                saida += ["", bloco]
        ctx.itens[(tipo, tuple(pags))] = ficam
        contagem["cortes"] += len(cortes)
        novas.append("\n".join(saida))

    if contagem["prosa"] or contagem["titulos"]:
        print(f"🖼️  Texto de dentro de figuras: {contagem['prosa']} trecho(s) de prosa "
              f"({contagem['emendados']} emendado(s) no parágrafo de cima) e {contagem['titulos']} "
              f"título(s) recuperados, nas páginas {resumir_intervalos(sorted(paginas))}")
    if contagem["cortes"]:
        print(f"   {contagem['cortes']} parágrafo(s) que o Docling emendou de uma coluna na outra "
              f"foi(ram) separado(s) para o texto entrar no meio")
    if contagem["aproximados"]:
        print(f"   ⚠️  {contagem['aproximados']} trecho(s) entraram depois do parágrafo inteiro: "
              f"o ponto do meio dele não foi achado no .md")
    if contagem["repetidos"] or contagem["linhas_repetidas"]:
        print(f"   Já estavam no .md, na mesma página, e ficaram de fora: {contagem['repetidos']} "
              f"trecho(s) inteiro(s) e {contagem['linhas_repetidas']} linha(s) de outros")
    return novas


# ============================================================
# NÍVEIS DOS TÍTULOS (marcadores do PDF)
# ============================================================
# O Docling marca todo título com o mesmo nível ("##"). Na montagem, se o PDF tem marcadores
# (o sumário do painel lateral do leitor de PDF):
#   - título que bate com um marcador (nome igual ou quase, página próxima) fica no nível
#     dele: topo do sumário (capítulo) = "#", o nível seguinte = "##", e assim por diante;
#   - título fora dos marcadores fica no nível do seu estilo de fonte, quando os títulos desse
#     estilo que bateram concordam; senão, um nível abaixo do último título de nível
#     conhecido. Nunca "#";
#   - marcador de capítulo ou seção cujo título não está no texto (o nome está na arte) entra
#     como título: o capítulo no começo da página dele; a seção antes da figura da página
#     que vem antes do primeiro título dela, ou antes desse título, se não houver figura.
# A página de cada linha vem do JSON salvo de cada trecho: nada é reconvertido.

TITULO_MD = re.compile(r"^(#{1,6}) +(\S.*)$")
CERCA_DE_CODIGO = re.compile(r"^(`{3,}|~{3,})")
MARCA_DE_LISTA = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
DISTANCIA_MAX_PAGINAS = 2         # entre a página do título e a do marcador
SEMELHANCA_MIN = 0.9              # nome com erro de digitação no marcador (difflib)
PREFIXO_MIN = 0.4                 # "Wealth" x "Wealth and Money": fração do nome mais longo
# Marcador que é o nome do título mais um índice ("Spells - A", "Spells-B", "Parte 2", "Itens - 10")
# é item de uma série de navegação, não o título: nem "quase igual" nem "começo do nome" casam
INDICE_DE_SERIE = re.compile(r"(?:\s*[-–—:]\s*|\s+)(?:\d{1,3}|[A-Z])$")
INSERIR_ATE_NIVEL = 1             # marcador sem título no texto entra até este nível (0 = capítulo)
ESTILO_MIN_TITULOS = 5            # títulos casados de um estilo para ele virar regra...
ESTILO_MIN_CONCORDANCIA = 0.8     # ...com pelo menos esta fração deles no mesmo nível
JANELA_ALINHAMENTO = 60           # linhas procuradas à frente para achar cada item do JSON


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


def ler_marcadores(pdf, paginas):
    """Marcadores que apontam para as páginas selecionadas, na ordem do sumário."""
    marcadores = []
    for ordem, item in enumerate(pdf.get_toc()):
        dest = item.get_dest()
        indice = dest.get_index() if dest is not None else None
        titulo = " ".join((item.get_title() or "").split())
        if titulo and indice is not None and indice + 1 in paginas:
            marcadores.append(SimpleNamespace(titulo=titulo, nivel=item.level, pagina=indice + 1,
                                              ordem=ordem, chave=chave_texto(titulo),
                                              chaves=chaves_titulo(titulo), usado=False))
    return marcadores


def itens_do_trecho(arq_json, pags, com_figuras=False):
    """Itens do corpo do DoclingDocument na ordem de leitura, com a página no PDF inteiro.
    Texto de dentro de figura não vai para o Markdown e fica de fora; com_figuras inclui a
    prosa e os títulos dele, na posição em que entram no .md (seção TEXTO DE DENTRO DAS FIGURAS)."""
    doc = json.loads(arq_json.read_text(encoding="utf-8"))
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
                recuperado=None))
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


def estilo_do_titulo(textpage, bbox, altura):
    """(tamanho efetivo, fonte, peso) do texto na linha do meio do título, ou None."""
    topo, base = bbox["t"], bbox["b"]
    if bbox.get("coord_origin") == "TOPLEFT":
        topo, base = altura - topo, altura - base
    y = (topo + base) / 2
    estilos = Counter()
    nome = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    matriz = pdfium_c.FS_MATRIX()
    for fracao in (0.1, 0.3, 0.5, 0.7, 0.9):
        x = bbox["l"] + (bbox["r"] - bbox["l"]) * fracao
        i = pdfium_c.FPDFText_GetCharIndexAtPos(textpage.raw, x, y, 2.0, 2.0)
        if i < 0:
            continue
        # O tamanho "nominal" costuma vir 1.0, com a escala real na matriz do texto
        escala = 1.0
        if pdfium_c.FPDFText_GetMatrix(textpage.raw, i, ctypes.byref(matriz)):
            escala = (matriz.c ** 2 + matriz.d ** 2) ** 0.5 or 1.0
        tamanho = round(pdfium_c.FPDFText_GetFontSize(textpage.raw, i) * escala)
        nome.value = b""
        pdfium_c.FPDFText_GetFontInfo(textpage.raw, i, nome, len(nome), ctypes.byref(flags))
        fonte = re.sub(r"^[A-Z]{6}\+", "", nome.value.decode("utf-8", "replace"))  # tira o prefixo de subconjunto
        estilos[(tamanho, fonte, pdfium_c.FPDFText_GetFontWeight(textpage.raw, i))] += 1
    return estilos.most_common(1)[0][0] if estilos else None


def casar_marcadores(titulos, marcadores):
    """Cada título, na ordem, fica com o marcador livre de nome igual (ou quase) mais perto
    da página dele. Numa segunda passada, um nome que é o começo do outro também vale."""
    por_pagina = defaultdict(list)
    for m in marcadores:
        por_pagina[m.pagina].append(m)

    def candidatos(t):
        return [m for p in range(t.pagina - DISTANCIA_MAX_PAGINAS, t.pagina + DISTANCIA_MAX_PAGINAS + 1)
                for m in por_pagina.get(p, []) if not m.usado]

    def de_serie(m, t):
        """O marcador é o título mais o índice de uma série ("Spells - A" para "Spells")."""
        nome = INDICE_DE_SERIE.sub("", m.titulo)
        return nome != m.titulo and bool(chaves_titulo(nome) & t.chaves)

    for t in titulos:
        if not t.chave:
            continue
        iguais = [m for m in candidatos(t) if m.chaves & t.chaves]
        if iguais:
            escolhido = min(iguais, key=lambda m: abs(m.pagina - t.pagina))
        else:
            notas = [(difflib.SequenceMatcher(None, m.chave, t.chave).ratio(), m)
                     for m in candidatos(t) if min(len(m.chave), len(t.chave)) >= 8 and not de_serie(m, t)]
            nota, escolhido = max(notas, key=lambda par: par[0], default=(0, None))
            if nota < SEMELHANCA_MIN:
                escolhido = None
        if escolhido:
            escolhido.usado = True
            t.marcador = escolhido
    for t in titulos:
        if t.marcador or not t.chave:
            continue
        escolhido = min((m for m in candidatos(t) if um_comeca_o_outro(m.chave, t.chave) and not de_serie(m, t)),
                        key=lambda m: abs(m.pagina - t.pagina), default=None)
        if escolhido:
            escolhido.usado = True
            t.marcador = escolhido


def juntar_titulos_quebrados(titulos, marcadores, linhas_partes):
    """Título que o Docling quebrou em dois ("MOVEMENT, POSITION," + "AND DISTANCE"): se os
    dois, seguidos, formam o nome de um marcador perto da página, viram um título só, casado
    com ele. Só o marcador decide: sem ele, dois títulos seguidos podem ser dois de verdade.
    Devolve os títulos que sobram e as linhas a apagar (o 2º pedaço e o branco antes dele)."""
    por_chave = defaultdict(list)
    for m in marcadores:
        por_chave[m.chave].append(m)
    restantes, apagar = [], set()
    k = 0
    while k < len(titulos):
        a = titulos[k]
        b = titulos[k + 1] if k + 1 < len(titulos) else None
        if (b is not None and b.parte == a.parte
                and not any(linhas_partes[a.parte][i].strip() for i in range(a.linha + 1, b.linha))):
            m = next((m for m in por_chave.get(a.chave + b.chave, [])
                      if abs(m.pagina - a.pagina) <= DISTANCIA_MAX_PAGINAS
                      and (not m.usado or m in (a.marcador, b.marcador))), None)
            if m is not None and a.marcador in (None, m):
                if b.marcador is not None:
                    b.marcador.usado = False
                m.usado, a.marcador = True, m
                a.texto = f"{a.texto} {b.texto}"
                a.chave, a.chaves = chave_texto(a.texto), chaves_titulo(a.texto)
                apagar.update((a.parte, i) for i in range(a.linha + 1, b.linha + 1))
                restantes.append(a)
                k += 2
                continue
        restantes.append(a)
        k += 1
    return restantes, apagar


def regras_de_estilo(titulos):
    """Estilo de fonte -> nível do marcador, quando os títulos casados desse estilo concordam."""
    niveis = defaultdict(Counter)
    for t in titulos:
        if t.marcador and t.estilo:
            niveis[t.estilo][t.marcador.nivel] += 1
    regras = {}
    for estilo, contagem in niveis.items():
        nivel, n = contagem.most_common(1)[0]
        total = sum(contagem.values())
        if total >= ESTILO_MIN_TITULOS and n / total >= ESTILO_MIN_CONCORDANCIA:
            regras[estilo] = nivel
    return regras


def marcadores_a_inserir(marcadores, sequencia, titulos, unidades):
    """Onde entra cada marcador sem título casado, até INSERIR_ATE_NIVEL. sequencia é a lista
    (parte, item, linha) de todos os itens, na ordem de leitura.
    Capítulo: antes do primeiro item da página dele. Seção: a janela vai do último título
    casado da página que vem antes dela no sumário (título de tabela não conta: a tabela
    "flutua" na ordem de leitura) até o primeiro que vem depois; entra antes de (1) uma
    figura fora das bordas da página (a arte com o nome; a da borda é decoração); (2) um
    parágrafo que começa com o nome dela ("Rings bestow..."); (3) esse título que vem depois;
    (4) senão, no começo da janela. Sem linha casada a até DISTANCIA_MAX_PAGINAS (página só de
    figura, texto simples, JSON perdido): entra no começo do .md do trecho, se a página dele
    for a primeira do trecho; senão, não entra, porque a posição seria chute.
    Devolve {(parte, linha): [marcadores]}."""
    # Página "corrente" de cada item, sempre crescente (para o bisect): o Docling às vezes lista
    # uma figura da página anterior depois do primeiro item da seguinte
    paginas, corrente = [], 0
    for _, item, _ in sequencia:
        corrente = max(corrente, item.pagina)
        paginas.append(corrente)
    posicao = {(n, linha): k for k, (n, _, linha) in enumerate(sequencia) if linha is not None}
    casados = sorted(((posicao[(t.parte, t.linha)], t.marcador, t.de_tabela) for t in titulos
                      if t.marcador and (t.parte, t.linha) in posicao), key=lambda c: c[0])
    parte_que_comeca_em = {pags[0]: n for n, (_, pags) in enumerate(unidades)}
    insercoes = defaultdict(list)
    for m in marcadores:
        if m.usado or m.nivel > INSERIR_ATE_NIVEL:
            continue
        inicio = bisect.bisect_left(paginas, m.pagina)
        if inicio == len(paginas) or paginas[inicio] > m.pagina + DISTANCIA_MAX_PAGINAS:
            if m.pagina in parte_que_comeca_em:
                insercoes[(parte_que_comeca_em[m.pagina], 0)].append(m)
            continue
        alvo = inicio
        if m.nivel > 0 and paginas[inicio] == m.pagina:
            fim_pagina = bisect.bisect_right(paginas, m.pagina)
            da_pagina = [(k, mc, tabela) for k, mc, tabela in casados if inicio <= k < fim_pagina]
            inicio = max((k + 1 for k, mc, tabela in da_pagina if mc.ordem < m.ordem and not tabela),
                         default=inicio)
            limite = next((k for k, mc, _ in da_pagina if k >= inicio and mc.ordem > m.ordem), None)
            janela = range(inicio, limite if limite is not None else fim_pagina)
            figura = next((k for k in janela if sequencia[k][1].tipo == "pictures"
                           and not sequencia[k][1].decoracao), None)
            pelo_nome = next((k for k in janela if len(m.chave) >= 4 and sequencia[k][1].tipo == "texts"
                              and sequencia[k][1].chave.startswith(m.chave)), None)
            alvo = next((k for k in (figura, pelo_nome, limite) if k is not None), inicio)
        while alvo < len(sequencia) and sequencia[alvo][2] is None:  # item sem linha no .md
            alvo += 1
        if alvo < len(sequencia) and paginas[alvo] <= m.pagina + DISTANCIA_MAX_PAGINAS:
            n, _, linha = sequencia[alvo]
            insercoes[(n, linha)].append(m)
        elif m.pagina in parte_que_comeca_em:
            insercoes[(parte_que_comeca_em[m.pagina], 0)].append(m)
    for lista in insercoes.values():
        lista.sort(key=lambda m: m.ordem)
    return insercoes


def ler_titulos(ctx, unidades, partes):
    """Linhas de cada parte do Markdown, a sequência (parte, item, linha) de todos os itens dos
    JSONs e os títulos, com a página (e a posição, quando a linha casou com um item)."""
    linhas_partes, sequencia, titulos = [], [], []
    for n, ((tipo, pags), texto) in enumerate(zip(unidades, partes)):
        linhas = texto.split("\n")
        itens = itens_da_unidade(ctx, tipo, pags)
        paginas, linha_de = alinhar_linhas(linhas, itens, pags[0])
        sequencia += [(n, item, linha) for item, linha in zip(itens, linha_de)]
        item_da_linha = {linha: item for item, linha in zip(itens, linha_de) if linha is not None}
        cerca = None  # cerca do bloco de código aberto (``` ou mais longa)
        for i, linha in enumerate(linhas):
            c = CERCA_DE_CODIGO.match(linha)
            if cerca is None and c:
                cerca = c.group(1)
                continue
            if cerca is not None:
                if linha.strip() and set(linha.strip()) == {cerca[0]} and len(linha.strip()) >= len(cerca):
                    cerca = None
                continue
            m = TITULO_MD.match(linha)
            if m:
                item = item_da_linha.get(i)
                seguinte = next((x for x in linhas[i + 1:] if x.strip()), "")
                titulos.append(SimpleNamespace(
                    parte=n, linha=i, nivel=len(m.group(1)), texto=m.group(2),
                    chave=chave_texto(m.group(2)), chaves=chaves_titulo(m.group(2)),
                    pagina=paginas[i], nativa=tipo == NATIVA, bbox=item.bbox if item else None,
                    de_tabela=seguinte.startswith("|"),  # título de tabela "flutua" na página
                    estilo=None, marcador=None))
        linhas_partes.append(linhas)
    return linhas_partes, sequencia, titulos


def aplicar_niveis(pdf, unidades, linhas_partes, sequencia, titulos, marcadores):
    """Reescreve os títulos no nível dos marcadores. Devolve as novas linhas de cada parte e
    os títulos finais, na ordem (parte, linha, nível, texto, página)."""
    # Estilo de fonte dos títulos de página nativa (a escaneada não tem fonte)
    por_pagina = defaultdict(list)
    for t in titulos:
        if t.nativa and t.bbox:
            por_pagina[t.pagina].append(t)
    for pag, lista in por_pagina.items():
        try:
            page = pdf[pag - 1]
            try:
                textpage = page.get_textpage()
                try:
                    for t in lista:
                        t.estilo = estilo_do_titulo(textpage, t.bbox, page.get_height())
                finally:
                    textpage.close()
            finally:
                page.close()
        except Exception as e:  # sem estilo, os títulos da página caem nas outras regras
            log.warning(f"Estilo dos títulos da página {pag} não lido ({type(e).__name__}: {e})")

    casar_marcadores(titulos, marcadores)
    total = len(titulos)
    titulos, apagar = juntar_titulos_quebrados(titulos, marcadores, linhas_partes)
    juntados = total - len(titulos)
    regras = regras_de_estilo(titulos)
    insercoes = marcadores_a_inserir(marcadores, sequencia, titulos, unidades)

    titulo_da_linha = {(t.parte, t.linha): t for t in titulos}
    contagem = Counter()
    ultimo = None  # nível do último título de nível conhecido
    pilha = []     # (nível calculado, nível escrito) dos títulos "pais" abertos

    def escrever(nivel):
        """Fecha saltos: um título fica no máximo um nível abaixo do pai ("Spells - A", só de
        navegação, não vira título, e os feitiços sobem de #### para ###). Devolve o nível."""
        while pilha and pilha[-1][0] >= nivel:
            pilha.pop()
        escrito = min(nivel, pilha[-1][1] + 1) if pilha else nivel
        pilha.append((nivel, escrito))
        return escrito

    novas, finais = [], []
    for n, linhas in enumerate(linhas_partes):
        saida = []
        for i, linha in enumerate(linhas):
            for m in insercoes.get((n, i), []):
                ultimo = min(6, m.nivel + 1)
                nivel = escrever(ultimo)
                finais.append(SimpleNamespace(parte=n, linha=len(saida), nivel=nivel,
                                              texto=m.titulo, pagina=m.pagina))
                saida += [f"{'#' * nivel} {m.titulo}", ""]
                contagem["inseridos"] += 1
            if (n, i) in apagar:  # 2º pedaço de um título quebrado, já juntado ao 1º
                continue
            t = titulo_da_linha.get((n, i))
            if t:
                if t.marcador:
                    calculado = ultimo = min(6, t.marcador.nivel + 1)
                    contagem["marcador"] += 1
                elif t.estilo in regras:
                    calculado = ultimo = min(6, max(2, regras[t.estilo] + 1))
                    contagem["estilo"] += 1
                else:
                    calculado = min(6, (ultimo or 1) + 1)
                    contagem["abaixo"] += 1
                nivel = escrever(calculado)
                finais.append(SimpleNamespace(parte=n, linha=len(saida), nivel=nivel,
                                              texto=t.texto, pagina=t.pagina))
                linha = f"{'#' * nivel} {t.texto}"
            saida.append(linha)
        novas.append(saida)
    print(f"   {contagem['marcador']} pelo marcador, {contagem['estilo']} pelo estilo da fonte, "
          f"{contagem['abaixo']} abaixo do anterior; {contagem['inseridos']} inserido(s) a partir "
          f"do marcador; {juntados} quebrado(s) em duas linhas, juntado(s)")
    return novas, finais


def ajustar_titulos(ctx, unidades, partes):
    """Etapa da montagem: níveis dos títulos pelos marcadores do PDF e links no sumário do
    livro. Sem nada a fazer, devolve as partes como vieram."""
    pdf = pdfium.PdfDocument(str(ctx.caminho_pdf))
    try:
        marcadores = []
        if NIVEIS_PELOS_MARCADORES:
            marcadores = ler_marcadores(pdf, {p for _, pags in unidades for p in pags})
        if not marcadores and not LINKS_NO_SUMARIO:
            return partes
        linhas_partes, sequencia, titulos = ler_titulos(ctx, unidades, partes)
        if marcadores:
            print(f"🔖 Ajustando os níveis dos títulos pelos {len(marcadores)} marcadores do PDF...")
            linhas_partes, titulos = aplicar_niveis(pdf, unidades, linhas_partes, sequencia,
                                                    titulos, marcadores)
        if LINKS_NO_SUMARIO:
            links_no_sumario(linhas_partes, titulos, LINKS_NO_SUMARIO)
        return ["\n".join(linhas) for linhas in linhas_partes]
    finally:
        pdf.close()


# ============================================================
# LINKS NO SUMÁRIO DO LIVRO
# ============================================================
# Com LINKS_NO_SUMARIO, cada entrada da página de sumário do livro ("Chapter 1: Getting
# Started | 8") vira link para o título correspondente no .md. O título é achado pelo nome,
# com a mesma comparação dos marcadores; o número da página desempata os repetidos, depois de
# descontar a diferença entre a numeração impressa e a do PDF (estimada pelas entradas cujo
# nome só aparece uma vez). Entrada sem título correspondente fica sem link.

NOMES_DE_SUMARIO = {"contents", "tableofcontents", "sumario", "sumário", "indice", "índice",
                    "conteudo", "conteúdo", "conteudos", "conteúdos"}
SUMARIO_ATE_PAGINA = 30           # o sumário é procurado só aqui (o índice remissivo fica no fim)
# Entradas em texto corrido. Com pontinhos guia, cabem várias na mesma linha (o Docling junta
# as linhas do sumário num parágrafo só): "Começo ..... 8 Meio ..... 20". Sem eles, uma por
# linha, terminada no número: "Capítulo 1: Começo 8"
PONTINHOS_GUIA = re.compile(r"[.·…_]{2,}")
ENTRADA_COM_PONTINHOS = re.compile(r"(?P<texto>(?:(?![.·…_]{2,})[^|])+?)\s*[.·…_]{2,}\s*(?P<pag>\d{1,4})(?!\d)")
ENTRADA_EM_LINHA = re.compile(r"^(?P<texto>.*[^\W\d_].*?)[\s.·…_]+(?P<pag>\d{1,4})\s*$")
MODOS_DE_LINK = {1: "Obsidian", 2: "GitHub/VS Code"}


def celulas_da_tabela(linha):
    """'| a | b |' -> ['a', 'b']"""
    linha = linha.strip()
    linha = linha[1:] if linha.startswith("|") else linha
    linha = linha[:-1] if linha.endswith("|") else linha
    return [c.strip() for c in linha.split("|")]


def alvo_obsidian(texto):
    """Título como o Obsidian o usa em link: sem # | ^ : [ ] %% e com espaços simples."""
    texto = html.unescape(texto).replace("\\", "")
    return " ".join(re.sub(r"[#|^:\[\]]|%%", " ", texto).split())


def destinos_obsidian(titulos):
    """Destino do wikilink de cada título: o texto dele. Se um título anterior tem o mesmo
    texto (o link iria para ele), o caminho desde o topo: Capítulo#Seção#Título. None se nem
    o caminho desambigua."""
    caminhos, pilha = [], []
    for t in titulos:
        while pilha and pilha[-1].nivel >= t.nivel:
            pilha.pop()
        pilha.append(t)
        caminhos.append("#".join(alvo_obsidian(x.texto) for x in pilha))
    repetidos = Counter(c.lower() for c in caminhos)
    destinos, vistos = {}, set()
    for t, caminho in zip(titulos, caminhos):
        texto = alvo_obsidian(t.texto)
        if texto.lower() not in vistos:
            destinos[id(t)] = texto
        elif repetidos[caminho.lower()] == 1:
            destinos[id(t)] = caminho
        else:
            destinos[id(t)] = None
        vistos.add(texto.lower())
    return destinos


def slug_github(texto):
    """Âncora que o GitHub (e o VS Code) gera para o título: minúsculas, sem pontuação,
    cada espaço vira hífen."""
    texto = html.unescape(texto).replace("\\", "").strip().lower()
    return re.sub(r"[^\w\- ]", "", texto).replace(" ", "-")


def destinos_github(titulos):
    """Âncora de cada título; os repetidos ganham -1, -2..., na ordem, como no GitHub."""
    ocorrencias, destinos = {}, {}
    for t in titulos:
        original = slug = slug_github(t.texto)
        while slug in ocorrencias:
            ocorrencias[original] += 1
            slug = f"{original}-{ocorrencias[original]}"
        ocorrencias[slug] = 0
        destinos[id(t)] = slug
    return destinos


def entradas_do_sumario(linhas_partes, posicoes):
    """Entradas "texto + página impressa" nas linhas do sumário: células de tabela seguidas de
    uma célula com número, ou texto corrido (ENTRADA_COM_PONTINHOS, ENTRADA_EM_LINHA). A de
    texto corrido guarda onde o nome está na linha, para trocá-lo pelo link."""
    entradas = []
    for n, i in posicoes:
        linha = linhas_partes[n][i]
        if linha.lstrip().startswith("|"):
            celulas = celulas_da_tabela(linha)
            for j in range(len(celulas) - 1):
                nome = re.sub(r"[\s.·…_]+$", "", celulas[j])  # sem os pontinhos guia
                if re.search(r"[^\W\d_]", nome) and re.fullmatch(r"\d{1,4}", celulas[j + 1]):
                    entradas.append(SimpleNamespace(parte=n, linha=i, coluna=j, texto=nome,
                                                    impressa=int(celulas[j + 1])))
            continue
        achados = list(ENTRADA_COM_PONTINHOS.finditer(linha)) if PONTINHOS_GUIA.search(linha) else []
        if not achados:
            achados = [m for m in [ENTRADA_EM_LINHA.match(linha)] if m]
        for m in achados:
            inicio, fim = m.span("texto")
            nome = MARCA_DE_LISTA.sub("", linha[inicio:fim]).strip()
            if not re.search(r"[^\W\d_]", nome):
                continue
            inicio += linha[inicio:fim].index(nome)
            entradas.append(SimpleNamespace(parte=n, linha=i, coluna=None, texto=nome,
                                            impressa=int(m.group("pag")), trecho=(inicio, inicio + len(nome))))
    return entradas


def palavras_de(texto):
    return re.findall(r"[^\W_]+", html.unescape(texto).lower())


def palavras_em_ordem(curtas, longas):
    """Todas as palavras de curtas aparecem em longas, na mesma ordem."""
    resto = iter(longas)
    return all(p in resto for p in curtas)


def titulos_candidatos(entrada, titulos):
    """[(nota, título)]: 3 = mesmo nome (também sem parênteses), 2 = quase igual, 1 = um nome
    é o começo do outro, ou a entrada abrevia o título ("Movement and Distance" tem as palavras,
    em ordem, de pelo menos metade de "Movement, Position, and Distance")."""
    chave, chaves = chave_texto(entrada.texto), chaves_titulo(entrada.texto)
    palavras = palavras_de(entrada.texto)
    parecido = difflib.SequenceMatcher(None, "", chave)
    candidatos = []
    for t in titulos:
        if chaves & t.chaves:
            candidatos.append((3, t))
            continue
        if min(len(chave), len(t.chave)) >= 8:
            parecido.set_seq1(t.chave)
            if parecido.real_quick_ratio() >= SEMELHANCA_MIN and parecido.ratio() >= SEMELHANCA_MIN:
                candidatos.append((2, t))
                continue
        if um_comeca_o_outro(chave, t.chave) or (
                len(palavras) >= 2 and 2 * len(palavras) >= len(t.palavras)
                and palavras_em_ordem(palavras, t.palavras)):
            candidatos.append((1, t))
    return candidatos


def links_no_sumario(linhas_partes, titulos, modo):
    """Põe links nas entradas da página de sumário do livro. Altera linhas_partes."""
    titulos = sorted(titulos, key=lambda t: (t.parte, t.linha))
    for t in titulos:
        t.chave, t.chaves, t.palavras = chave_texto(t.texto), chaves_titulo(t.texto), palavras_de(t.texto)
    k_sumario = next((k for k, t in enumerate(titulos) if t.pagina <= SUMARIO_ATE_PAGINA
                      and t.chave in NOMES_DE_SUMARIO), None)
    if k_sumario is None:
        print("🔗 Página de sumário não encontrada: sem links.")
        return

    # Linhas do sumário: do título dele até o próximo título
    inicio = (titulos[k_sumario].parte, titulos[k_sumario].linha)
    fim = ((titulos[k_sumario + 1].parte, titulos[k_sumario + 1].linha)
           if k_sumario + 1 < len(titulos) else (len(linhas_partes), 0))
    posicoes = [(n, i) for n in range(inicio[0], min(fim[0] + 1, len(linhas_partes)))
                for i in range(len(linhas_partes[n])) if inicio < (n, i) < fim]
    entradas = entradas_do_sumario(linhas_partes, posicoes)
    alvos = [t for k, t in enumerate(titulos) if k != k_sumario]
    for e in entradas:
        e.candidatos = titulos_candidatos(e, alvos)

    # Numeração impressa x página do PDF, pelas entradas cujo nome só aparece uma vez
    diferencas = Counter()
    for e in entradas:
        exatos = [t for nota, t in e.candidatos if nota == 3]
        if len(exatos) == 1:
            diferencas[exatos[0].pagina - e.impressa] += 1
    deslocamento = diferencas.most_common(1)[0][0] if diferencas else None

    destinos = destinos_obsidian(titulos) if modo == 1 else destinos_github(titulos)
    por_linha = defaultdict(list)
    sem_link = []
    for e in entradas:
        alvo = None
        if e.candidatos:
            melhor = max(nota for nota, _ in e.candidatos)
            topo = [t for nota, t in e.candidatos if nota == melhor]
            if melhor == 3 and len(topo) == 1:
                alvo = topo[0]
            elif deslocamento is not None:
                esperada = e.impressa + deslocamento
                perto = [(nota, t) for nota, t in e.candidatos
                         if abs(t.pagina - esperada) <= DISTANCIA_MAX_PAGINAS]
                if perto:
                    alvo = max(perto, key=lambda c: (c[0], -abs(c[1].pagina - esperada)))[1]
            elif len(topo) == 1:
                alvo = topo[0]
        destino = destinos.get(id(alvo)) if alvo else None
        if destino is None:
            sem_link.append(e.texto)
            continue
        if modo == 1:
            barra = "\\|" if e.coluna is not None else "|"  # dentro de tabela a barra é escapada
            e.link = f"[[#{destino}{barra}{e.texto}]]"
        else:
            e.link = f"[{e.texto}](#{destino})"
        por_linha[(e.parte, e.linha)].append(e)

    for (n, i), lista in por_linha.items():
        if lista[0].coluna is not None:
            celulas = celulas_da_tabela(linhas_partes[n][i])
            for e in lista:
                celulas[e.coluna] = e.link
            linhas_partes[n][i] = "| " + " | ".join(celulas) + " |"
        else:
            linha = linhas_partes[n][i]
            for e in sorted(lista, key=lambda e: -e.trecho[0]):  # da direita para a esquerda
                linha = linha[:e.trecho[0]] + e.link + linha[e.trecho[1]:]
            linhas_partes[n][i] = linha
    com_link = len(entradas) - len(sem_link)
    print(f"🔗 Sumário: {com_link} de {len(entradas)} entradas com link ({MODOS_DE_LINK[modo]})"
          + (f"; sem link: {', '.join(sem_link[:8])}{'...' if len(sem_link) > 8 else ''}"
             if sem_link else ""))


# ============================================================
# PROCESSAMENTO DE UM PDF
# ============================================================

def perguntar_modo():
    print("\n--- 🔍 TIPO DAS PÁGINAS ---")
    print("  [1] Automático, página a página (recomendado)")
    print("  [2] Tratar tudo como PDF nativo (texto digital)")
    print("  [3] Tratar tudo como escaneado (OCR forçado em tudo)")
    escolha = input("\n👉 Opção [1]: ").strip()
    return {"2": NATIVA, "3": ESCANEADA}.get(escolha, "auto")


def processar_pdf(caminho_pdf, opcoes, vigia, prefixo="", interativo=False):
    caminho_pdf = Path(caminho_pdf)
    nome_base = caminho_pdf.stem
    pasta_saida = Path(opcoes.saida) if opcoes.saida else caminho_pdf.parent
    pasta_saida.mkdir(parents=True, exist_ok=True)

    pdf = pdfium.PdfDocument(str(caminho_pdf))
    try:
        total = len(pdf)
        print(f"\n📄 {prefixo}'{caminho_pdf.name}' — {total} página(s)")

        if interativo:
            print("\n--- 📄 SELEÇÃO DE PÁGINAS ---")
            print("Exemplos: 'todas', '406', '10-20', '1, 5, 10-15'")
            paginas = parse_paginas(input("\n👉 Páginas: "), total)
            modo = perguntar_modo()
        else:
            paginas = parse_paginas(opcoes.paginas, total)
            modo = MODOS_CLI[opcoes.modo]

        if not paginas:
            print("❌ Nenhuma página válida selecionada. Pulando.")
            return

        seguro = nome_seguro(nome_base)
        ctx = SimpleNamespace(
            pdf=pdf, caminho_pdf=caminho_pdf.resolve(), nome_base=nome_base, prefixo=prefixo,
            pasta_cache=pasta_saida / f"{seguro}_docling",
            pasta_unidades=(pasta_saida / f"{seguro}_docling" / "unidades").resolve(),
            pasta_imgs=(pasta_saida / f"{seguro}_imagens").resolve(),
            nivel_base=NIVEL_ALTERNATIVO if opcoes.leitor_alternativo else NIVEL_NORMAL,
            paginas_problema=0, falhas_seguidas=0,
        )
        preparar_cache(ctx, configuracao_atual(caminho_pdf), opcoes.recomecar)
        tempo_inicio = time.time()

        # [1/3] Classificação
        print(f"🔍 [1/3] Classificando {len(paginas)} página(s)...")
        if modo == "auto":
            tipos = {p: classificar_pagina(pdf, p - 1)
                     for p in tqdm(paginas, desc="Analisando", unit="pág",
                                   leave=False, dynamic_ncols=True)}
        else:
            tipos = {p: modo for p in paginas}

        nativas = [p for p in paginas if tipos[p] == NATIVA]
        escaneadas = [p for p in paginas if tipos[p] == ESCANEADA]
        print(f"   Nativas    ({len(nativas)}): {resumir_intervalos(nativas)}")
        print(f"   Escaneadas ({len(escaneadas)}): {resumir_intervalos(escaneadas)}")

        unidades = montar_unidades(paginas, tipos)
        feitas = sum(len(p) for t, p in unidades if unidade_pronta(ctx, t, p))

        if feitas and interativo:
            r = input(f"\n♻️  Há {feitas} página(s) já convertidas. "
                      f"[Enter] continuar de onde parou / [r] recomeçar: ").strip().lower()
            if r == "r":
                limpar_cache(ctx)
                ctx.pasta_unidades.mkdir(parents=True, exist_ok=True)
                feitas = 0
        elif feitas:
            print(f"♻️  Retomando: {feitas} de {len(paginas)} página(s) já convertidas.")

        # [2/3] Conversão: nativas primeiro, depois escaneadas (um conjunto de modelos por vez)
        if feitas < len(paginas):
            vigia.mostrar_gpu()
        print(f"🔥 [2/3] Convertendo {len(paginas) - feitas} página(s)...")
        formato = ("{desc}{percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} pág "
                   "[{elapsed}<{remaining}, {rate_fmt}{postfix}]")
        with logging_redirect_tqdm(), tqdm(total=len(paginas), initial=feitas, unit="pág",
                                           bar_format=formato, dynamic_ncols=True) as barra:
            for tipo in (NATIVA, ESCANEADA):
                pendentes = [p for t, p in unidades
                             if t == tipo and not unidade_pronta(ctx, t, p)]
                if pendentes:
                    converter_tipo(vigia, tipo, pendentes, ctx, barra)
            barra.set_description(f"{prefixo}Concluído")
            barra.set_postfix_str("")
    finally:
        pdf.close()

    # [3/3] Montagem do Markdown final a partir das unidades salvas
    output_md = pasta_saida / nome_saida(nome_base, paginas, total)
    print(f"💾 [3/3] Salvando em '{output_md}'...")
    partes = []
    for tipo, pags in unidades:
        arq = arquivos_unidade(ctx, tipo, pags).md
        if arq.exists():
            partes.append(arq.read_text(encoding="utf-8").strip())
        else:
            partes.append(f"<!-- ERRO: páginas {resumir_intervalos(pags)} não convertidas -->")
    if RECUPERAR_TEXTO_DAS_FIGURAS:
        try:
            partes = recuperar_texto_das_figuras(ctx, unidades, partes)
        except Exception as e:
            ctx.itens = None  # os títulos voltam a ler os itens sem o texto das figuras
            log.warning(f"Texto de dentro das figuras não recuperado ({type(e).__name__}: {e}); "
                        f"fica de fora, como o Docling gerou.")
    if NIVEIS_PELOS_MARCADORES or LINKS_NO_SUMARIO:
        try:
            partes = ajustar_titulos(ctx, unidades, partes)
        except Exception as e:
            log.warning(f"Títulos não ajustados ({type(e).__name__}: {e}); "
                        f"ficam como o Docling gerou, sem links no sumário.")
    output_md.write_text(separador_md().join(partes) + "\n", encoding="utf-8")

    relatorio_qualidade(unidades, ctx, pasta_saida / f"{nome_base}_qualidade.csv")

    print(f"\n✅ Concluído em {time.time() - tempo_inicio:.1f}s")
    print(f"📄 Markdown: {output_md}")
    if SALVAR_FIGURAS and ctx.pasta_imgs.exists():
        print(f"🖼️  Figuras:  {ctx.pasta_imgs}")
    print(f"🗂️  JSON e progresso: {ctx.pasta_unidades}")


# ============================================================
# ENTRADA (interativa ou linha de comando)
# ============================================================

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
    global SALVAR_FIGURAS, LINKS_NO_SUMARIO
    opcoes = ler_argumentos()
    figuras = ler_variavel(VARIAVEL_FIGURAS, ("0", "1"))
    if figuras is not None:
        SALVAR_FIGURAS = figuras == "1"
    links = ler_variavel(VARIAVEL_LINKS, ("0", "1", "2"))
    if links is not None:
        LINKS_NO_SUMARIO = int(links)
    if opcoes.com_figuras:
        SALVAR_FIGURAS = True
    elif opcoes.sem_figuras:
        SALVAR_FIGURAS = False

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


if __name__ == "__main__":
    mp.freeze_support()
    main()
