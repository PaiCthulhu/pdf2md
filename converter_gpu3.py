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
"""

import argparse
import csv
import faulthandler
import hashlib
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
MARCAR_QUEBRA_DE_PAGINA = False   # True insere "<!-- page break -->" entre páginas
MARCADOR_PAGINA = "<!-- page break -->"

VERSAO_CACHE = 2                  # Mude para invalidar todo progresso salvo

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
            opts.table_structure_options.do_cell_matching = not forcar_ocr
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
        if result.status == d.ConversionStatus.PARTIAL_SUCCESS:
            log.warning(f"Conversão parcial nas páginas {resumir_intervalos(pags)}.")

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


def _processo_docling(conn, lote_inicial, caminho_log):
    """Ponto de entrada do processo filho."""
    global _ARQ_LOG_CRASH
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
                                     args=(filho, self.lote, str(self.log)), daemon=True)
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
            barra.update(len(pags))
            return [r[1]], r[2]
        motivo = r[1]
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
            paginas_problema=0,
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
    ap.add_argument("--sem-figuras", action="store_true",
                    help="Não extrai figuras (só o marcador <!-- image -->)")
    ap.add_argument("--leitor-alternativo", action="store_true",
                    help="Usa o leitor de PDF pypdfium2 desde o início "
                         "(para PDFs em que o leitor padrão cai em muitas páginas)")
    return ap.parse_args()


def main():
    global SALVAR_FIGURAS
    opcoes = ler_argumentos()
    if opcoes.sem_figuras:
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
