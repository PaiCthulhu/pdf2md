"""Converte só a página escaneada com as opções do script, variando do_cell_matching.

Uso (com HF_HOME e EASYOCR_MODULE_PATH no ambiente, com os valores do .env):
  .venv/Scripts/python.exe -I testes/teste_cell_matching.py <pdf misto>
No docling 2.142, False devolve a tabela com as células vazias e True preenche. Rode de novo ao
atualizar o docling: se False passar a funcionar, a correção em criar_conversor pode ser revista.
Roda na GPU: não use com uma conversão em andamento.
"""
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import (
    ThreadedPdfPipelineOptions, AcceleratorOptions, AcceleratorDevice, EasyOcrOptions, TableFormerMode,
)
from docling.document_converter import DocumentConverter, PdfFormatOption

pdf = Path(sys.argv[1])
for cell_matching in (False, True):
    opts = ThreadedPdfPipelineOptions()
    opts.images_scale = 2.0
    opts.do_ocr = True
    opts.ocr_options = EasyOcrOptions(lang=["en"], force_full_page_ocr=True)
    opts.do_table_structure = True
    opts.table_structure_options.mode = TableFormerMode.ACCURATE
    opts.table_structure_options.do_cell_matching = cell_matching
    opts.accelerator_options = AcceleratorOptions(num_threads=8, device=AcceleratorDevice.CUDA)
    conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
    doc = conv.convert(pdf, page_range=(2, 2)).document
    print(f"\n===== do_cell_matching={cell_matching}")
    for t in doc.tables:
        print(t.export_to_markdown(doc))
