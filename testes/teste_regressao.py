"""Teste de regressão: confere que uma mudança no conversor não alterou a saída.

Compara a saída de agora com a referência guardada nas fixtures (gerar_fixtures_core.py). Cada
base é uma pasta com o PDF e uma pasta referencia\\ no formato da saída do conversor.
- montagem (sem GPU, ~1 min): remonta cada base a partir do progresso salvo da referência
  (testes/remontar_titulos.py) e compara com o _completo.md dela. Cobre o texto de dentro das
  figuras, os níveis dos títulos e os links do sumário.
- conversao (GPU, ~4 min): converte de novo a amostra (core_amostra) com o converter_gpu3.py,
  do zero, e compara o .md e o CSV de qualidade (o CSV com TOLERANCIA_CSV). Cobre também o
  Docling. O JSON não é comparado: muda a cada conversão (binary_hash e caixas com variação de
  centésimos de ponto), e o que importa dele chega ao .md.
- tudo: os dois.

Com --atualizar, a saída de agora vira a referência, depois de mostrar a diferença. Só use
depois de conferir que a diferença é a esperada. Na montagem, troca só o _completo.md de cada
base; na conversão, a referência inteira da amostra (md, CSV e progresso salvo).

A referência foi gerada com PDF2MD_FIGURAS=0 e PDF2MD_LINKS_SUMARIO=1, e o teste fixa os dois.
A conversão usa HF_HOME e EASYOCR_MODULE_PATH do ambiente: exporte os valores do .env.

Uso: .venv/Scripts/python.exe -I -X utf8 testes/teste_regressao.py <pasta do script> <pasta das fixtures> <pasta de trabalho> [montagem|conversao|tudo] [--atualizar]
"""
import difflib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASES_DA_MONTAGEM = ("core_completo", "core_amostra")
BASE_DA_CONVERSAO = "core_amostra"
LINKS_DA_REFERENCIA = 1          # PDF2MD_LINKS_SUMARIO da referência
DIFF_NA_TELA = 40                # linhas do diff mostradas; o diff inteiro vai para um arquivo
# Duas conversões iguais na GPU dão o mesmo .md, mas as notas do CSV variam na 3ª casa decimal
# (média da pág. 26 da amostra: 0.914 e 0.915). Número do CSV com diferença até aqui é igual.
TOLERANCIA_CSV = 0.01


class Base:
    """Uma base das fixtures: o PDF e a referência (<nome>_completo.md, CSV, <seguro>_docling)."""

    def __init__(self, c, pasta):
        pdfs = sorted(pasta.glob("*.pdf"))
        if len(pdfs) != 1:
            raise SystemExit(f"❌ {pasta} precisa ter exatamente um PDF")
        self.nome, self.pasta, self.pdf = pasta.name, pasta, pdfs[0]
        self.referencia = pasta / "referencia"
        self.md = f"{self.pdf.stem}_completo.md"
        self.csv = f"{self.pdf.stem}_qualidade.csv"
        self.cache = f"{c.nome_seguro(self.pdf.stem)}_docling"


def comparar(rotulo, atual, referencia, arq_diff):
    """Compara dois textos. Na diferença, grava o diff inteiro em arq_diff e mostra o começo."""
    if atual == referencia:
        print(f"   ✅ {rotulo}: igual à referência")
        return True
    linhas = list(difflib.unified_diff(referencia.splitlines(), atual.splitlines(),
                                       "referência", "agora", n=1, lineterm=""))
    mudadas = sum(1 for l in linhas[2:] if l[:1] in "+-")
    arq_diff.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print(f"   ❌ {rotulo}: {mudadas} linha(s) de diferença; diff inteiro em {arq_diff}")
    for linha in linhas[2:2 + DIFF_NA_TELA]:
        print("      " + linha)
    if len(linhas) > 2 + DIFF_NA_TELA:
        print("      ...")
    return False


def numero(celula):
    try:
        return float(celula)
    except ValueError:
        return None


def variacao_tolerada(atual, referencia):
    """(quantos números mudaram, maior variação) se os dois CSVs só diferem em números com
    diferença até TOLERANCIA_CSV; None se diferem em outra coisa."""
    linhas_a, linhas_r = atual.splitlines(), referencia.splitlines()
    if len(linhas_a) != len(linhas_r):
        return None
    quantos, maior = 0, 0.0
    for la, lr in zip(linhas_a, linhas_r):
        celulas_a, celulas_r = la.split(","), lr.split(",")
        if len(celulas_a) != len(celulas_r):
            return None
        for a, r in zip(celulas_a, celulas_r):
            if a == r:
                continue
            na, nr = numero(a), numero(r)
            if na is None or nr is None or abs(na - nr) > TOLERANCIA_CSV:
                return None
            quantos, maior = quantos + 1, max(maior, abs(na - nr))
    return quantos, maior


def comparar_csv(rotulo, atual, referencia, arq_diff):
    """Como comparar, mas aceita número com diferença até TOLERANCIA_CSV."""
    variacao = variacao_tolerada(atual, referencia) if atual != referencia else None
    if variacao:
        print(f"   ✅ {rotulo}: igual à referência ({variacao[0]} número(s) variaram até "
              f"{variacao[1]:.3f}, dentro da tolerância de {TOLERANCIA_CSV})")
        return True
    return comparar(rotulo, atual, referencia, arq_diff)


def montagem(c, bases, trabalho, atualizar):
    from remontar_titulos import remontar
    c.LINKS_NO_SUMARIO = LINKS_DA_REFERENCIA
    print("🧩 Montagem, sem GPU")
    tudo_igual = True
    for base in bases:
        inicio = time.time()
        md_ref = base.referencia / base.md
        if not (base.referencia / base.cache / "unidades").exists():
            raise SystemExit(f"❌ {base.referencia / base.cache} não existe. Na amostra, a referência sai da "
                             "primeira conversão: rode o modo conversao com --atualizar")
        if not md_ref.exists() and not atualizar:
            raise SystemExit(f"❌ {md_ref} não existe: rode com --atualizar para criar a referência")
        atual = remontar(c, base.pdf, base.referencia / base.cache)
        print(f"   ⏱️  {base.nome}: {time.time() - inicio:.1f}s")
        referencia = md_ref.read_text(encoding="utf-8") if md_ref.exists() else ""
        if not comparar(f"{base.nome} .md", atual, referencia, trabalho / f"montagem_{base.nome}.diff"):
            tudo_igual = False
            if atualizar:
                md_ref.write_text(atual, encoding="utf-8")
                print(f"   💾 referência atualizada: {md_ref}")
    return tudo_igual


def conversao(c, base, script, trabalho, atualizar):
    print("🔥 Conversão na GPU")
    for variavel in ("HF_HOME", "EASYOCR_MODULE_PATH"):
        if not os.environ.get(variavel):
            raise SystemExit(f"❌ {variavel} não está definida: sem ela, os modelos são baixados para "
                             "o cache padrão. Exporte os valores do .env")
    saida = trabalho / "conversao"
    saida.mkdir(parents=True, exist_ok=True)
    ambiente = dict(os.environ, PYTHONUTF8="1", PDF2MD_FIGURAS="0", PDF2MD_LINKS_SUMARIO=str(LINKS_DA_REFERENCIA))
    log = saida / "execucao.log"
    inicio = time.time()
    with open(log, "w", encoding="utf-8") as arq_log:
        # --recomecar: converte do zero mesmo que a pasta de trabalho tenha progresso de outra rodada
        ret = subprocess.run([sys.executable, str(script), str(base.pdf), "-o", str(saida), "--recomecar"],
                             cwd=saida, env=ambiente, stdout=arq_log, stderr=subprocess.STDOUT).returncode
    print(f"   ⏱️  {time.time() - inicio:.0f}s, código {ret}; log em {log}")
    if ret != 0 or not (saida / base.md).exists():
        raise SystemExit(f"❌ A conversão falhou: veja {log}")

    tudo_igual = True
    for nome in (base.md, base.csv):
        ref = base.referencia / nome
        if not ref.exists() and not atualizar:
            raise SystemExit(f"❌ {ref} não existe: rode com --atualizar para criar a referência")
        referencia = ref.read_text(encoding="utf-8") if ref.exists() else ""
        atual = (saida / nome).read_text(encoding="utf-8")
        compara = comparar_csv if nome == base.csv else comparar
        tudo_igual &= compara(f"{base.nome} {Path(nome).suffix}", atual, referencia, trabalho / f"conversao_{nome}.diff")
    if atualizar and not tudo_igual:
        shutil.rmtree(base.referencia, ignore_errors=True)
        base.referencia.mkdir()
        shutil.copy2(saida / base.md, base.referencia / base.md)
        shutil.copy2(saida / base.csv, base.referencia / base.csv)
        shutil.copytree(saida / base.cache, base.referencia / base.cache, ignore=shutil.ignore_patterns("*.tmp"))
        print(f"   💾 referência atualizada: {base.referencia}")
    return tudo_igual


if __name__ == "__main__":
    argumentos = [a for a in sys.argv[1:] if a != "--atualizar"]
    atualizar = "--atualizar" in sys.argv[1:]
    if len(argumentos) not in (3, 4) or (len(argumentos) == 4 and argumentos[3] not in ("montagem", "conversao", "tudo")):
        raise SystemExit(__doc__)
    pasta_script, fixtures, trabalho = (Path(a).resolve() for a in argumentos[:3])
    modo = argumentos[3] if len(argumentos) == 4 else "montagem"

    sys.path.insert(0, str(pasta_script))
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # o -I não põe a pasta do teste no caminho
    import converter_gpu3 as c  # noqa: E402

    trabalho.mkdir(parents=True, exist_ok=True)
    resultados = []
    if modo in ("montagem", "tudo"):
        bases = [Base(c, fixtures / nome) for nome in BASES_DA_MONTAGEM]
        resultados.append(montagem(c, bases, trabalho, atualizar))
    if modo in ("conversao", "tudo"):
        resultados.append(conversao(c, Base(c, fixtures / BASE_DA_CONVERSAO), pasta_script / "converter_gpu3.py",
                                    trabalho, atualizar))
    if all(resultados):
        print("✅ Tudo igual à referência")
    elif atualizar:
        print("💾 Referência atualizada com a saída de agora")
    else:
        print("❌ A saída mudou: confira os diffs. Se a mudança é a esperada, rode de novo com --atualizar")
        sys.exit(1)
