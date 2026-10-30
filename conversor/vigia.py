"""Vigia do processo, do lado do script principal: mantém o Docling num processo filho e o
reinicia se ele cair ou travar."""

import multiprocessing as mp
import time
from pathlib import Path

from . import config
from .config import TEMPO_LIMITE_BASE, TEMPO_LIMITE_POR_PAGINA, ARQUIVO_LOG_CRASH
from .util import resumir_intervalos, agora
from .processo_docling import _processo_docling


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
                                     args=(filho, self.lote, str(self.log), config.SALVAR_FIGURAS),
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
