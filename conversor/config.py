"""Configuração: as constantes do conversor e o log.

SALVAR_FIGURAS e LINKS_NO_SUMARIO mudam em tempo de execução: main() troca as duas pelas
variáveis de ambiente e pela linha de comando, o processo do Docling recebe SALVAR_FIGURAS do
processo principal, e os testes trocam LINKS_NO_SUMARIO. Por isso, leia e troque as duas sempre
como config.SALVAR_FIGURAS e config.LINKS_NO_SUMARIO, depois de "from . import config", nunca
com from-import: "from .config import SALVAR_FIGURAS" guardaria uma cópia do valor padrão, e a
opção deixaria de fazer efeito sem erro."""

import logging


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
# Muda em tempo de execução (main, processo do Docling): leia sempre como config.SALVAR_FIGURAS
SALVAR_FIGURAS = True             # PNGs em <nome>_imagens/ referenciados no Markdown
# PDF2MD_FIGURAS=0 ou 1 no ambiente troca esse padrão sem mexer no código
# (--com-figuras e --sem-figuras vencem a variável)
VARIAVEL_FIGURAS = "PDF2MD_FIGURAS"
NIVEIS_PELOS_MARCADORES = True    # títulos no nível do sumário (marcadores) do PDF, se houver
# Prosa e títulos do livro que o Docling deixou dentro da caixa de uma figura, e que por isso
# sumiam do Markdown, voltam na montagem (seção TEXTO DE DENTRO DAS FIGURAS)
RECUPERAR_TEXTO_DAS_FIGURAS = True
# Tira do Markdown os caracteres invisíveis da extração (soft hyphen, \x08) e devolve os traços
# que o Docling trocou por "-" ou engoliu na quebra de linha, com o texto do PDF como prova
# (conversor/montagem/caracteres.py)
NORMALIZAR_CARACTERES = True
# Refaz pelo texto do PDF as células que o Docling encheu errado, exporta mescla e cabeçalho de
# várias linhas como no livro, converte em texto o bloco marcado como tabela e marca com ⚠️ a
# tabela que precisa de revisão (conversor/montagem/tabelas.py)
AJUSTAR_TABELAS = True
# Links nas entradas da página de sumário do livro para os títulos do .md:
# 0 = sem links · 1 = Obsidian ([[#Título|texto]]) · 2 = GitHub/VS Code ([texto](#titulo))
# Muda em tempo de execução (main, testes): leia sempre como config.LINKS_NO_SUMARIO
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
