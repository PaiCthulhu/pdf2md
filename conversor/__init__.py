"""Conversor PDF -> Markdown com Docling, em módulos. A entrada é o pdf2md.py, na raiz.

Este arquivo roda antes de qualquer módulo do pacote, no processo principal e no do Docling:
por isso os avisos do Hugging Face e do transformers são silenciados aqui."""

import os
import warnings


# Silencia avisos inofensivos do Hugging Face / transformers que quebram a barra.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")
warnings.filterwarnings("ignore", message=".*symlinks.*")
warnings.filterwarnings("ignore", message=".*unauthenticated requests.*")
warnings.filterwarnings("ignore", message=".*tie_word_embeddings.*")
