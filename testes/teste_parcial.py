"""Força PARTIAL_SUCCESS (document_timeout minúsculo) e confere que _Docling.converter acusa a falha.

Uso (com HF_HOME e EASYOCR_MODULE_PATH no ambiente, com os valores do .env):
  .venv/Scripts/python.exe -I testes/teste_parcial.py <pasta do pdf2md.py> <pdf nativo6> <pasta de saída>
Esperado: controle "6 de 6"; com 0.5 s e 0.001 s, "RuntimeError -> Docling descartou 6 de 6 ...".
Roda o Docling no próprio processo, na GPU: não use com uma conversão em andamento.
"""
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, sys.argv[1])
from conversor.config import NATIVA, NIVEL_NORMAL  # noqa: E402
from conversor.processo_docling import _Docling  # noqa: E402

pdf, saida = sys.argv[2], Path(sys.argv[3])
saida.mkdir(parents=True, exist_ok=True)
motor = _Docling(None)
OpcoesOrig = motor.d.Opcoes


def usar_timeout(segundos):
    def fabrica():
        o = OpcoesOrig()
        o.document_timeout = segundos
        return o
    motor.d.Opcoes = fabrica
    motor.chave = None  # força recriar o conversor com a opção nova


job = dict(pdf=pdf, tipo=NATIVA, pags=list(range(1, 7)), nivel=NIVEL_NORMAL,
           pasta_unidades=str(saida), pasta_imgs=str(saida / "imgs"), nome_base="t5")

usar_timeout(None)
md, _, _ = motor.converter(**job)
print(f"controle sem timeout: ok, {md.count('Quarterly Sales Report')} de 6 páginas no markdown")

for t in (0.5, 0.001):
    usar_timeout(t)
    try:
        md, _, _ = motor.converter(**job)
        print(f"timeout {t}s: passou sem erro ({md.count('Quarterly Sales Report')} de 6 páginas)")
    except RuntimeError as e:
        print(f"timeout {t}s: RuntimeError -> {str(e)[:160]}")
motor.fechar()
