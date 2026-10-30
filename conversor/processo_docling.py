"""Processo do Docling: roda isolado, e um crash aqui não derruba o script.

É o único módulo que usa torch e Docling, e a classe _Docling só é criada dentro do processo
filho. Com "spawn", o filho importa este módulo de novo e vê o valor padrão das constantes: toda
opção que muda o Docling chega pelos args de Vigia.iniciar, como SALVAR_FIGURAS."""

import faulthandler
import io
import json
import logging
import signal
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pypdfium2 as pdfium

from . import config
from .config import (
    IDIOMAS_OCR, IMAGES_SCALE, NUM_THREADS, LOTE_TABELAS, FORMULAS_EM_LATEX, BLOCOS_DE_CODIGO,
    MARCAR_QUEBRA_DE_PAGINA, MARCADOR_PAGINA, ESCANEADA, NIVEL_NORMAL, NIVEL_ALTERNATIVO,
    NIVEL_SEGURO, OBS_ALTERNATIVO, OBS_SEGURO, ROTULO_NIVEL, log,
)
from .util import resumir_intervalos, gravar_atomico, erro_de_memoria, id_unidade, agora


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
            opts.generate_picture_images = config.SALVAR_FIGURAS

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
        if not config.SALVAR_FIGURAS or self.d.ImageRefMode is None:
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
            kwargs["image_mode"] = modo.REFERENCED if config.SALVAR_FIGURAS else modo.PLACEHOLDER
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
    global _ARQ_LOG_CRASH
    # Com "spawn" o filho reimporta o módulo e veria o padrão, não o --sem-figuras
    config.SALVAR_FIGURAS = salvar_figuras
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
