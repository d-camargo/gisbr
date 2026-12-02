# -*- coding: utf-8 -*-
"""Arquivos temporarios da sessao do plugin.

Camadas de WFS/ArcGIS leem de arquivo, entao o arquivo nao pode ser apagado
logo apos criar a camada. Todos ficam em UM diretorio de sessao
(`gisbr_*` sob o tempdir), removido no encerramento do processo (atexit).
Na primeira criacao do diretorio, restos de sessoes que cairam (diretorios
`gisbr_*` sem uso por mais de IDADE_MAXIMA_S) sao apagados. Cada arquivo novo
"toca" (mtime) o diretorio da sessao, entao uma sessao longa mas ativa nao e
confundida com resto de sessao morta.
"""
import atexit
import os
import shutil
import tempfile
import time

PREFIXO = "gisbr_"
# Idade (mtime do diretorio) a partir da qual um gisbr_* e considerado resto de
# sessao que caiu. 7 dias: folga larga para sessoes longas de outra instancia.
IDADE_MAXIMA_S = 7 * 24 * 3600

_dir_sessao = None


def varre_antigos(max_idade_s=IDADE_MAXIMA_S):
    """Apaga `gisbr_*` do tempdir com mtime mais velho que `max_idade_s`."""
    base = tempfile.gettempdir()
    limite = time.time() - max_idade_s
    try:
        nomes = os.listdir(base)
    except OSError:
        return
    for nome in nomes:
        if not nome.startswith(PREFIXO):
            continue
        caminho = os.path.join(base, nome)
        try:
            if os.path.isdir(caminho) and not os.path.islink(caminho) \
                    and os.path.getmtime(caminho) < limite:
                shutil.rmtree(caminho, ignore_errors=True)
        except OSError:
            pass


def limpa_sessao():
    """Remove o diretorio da sessao (registrado em atexit)."""
    global _dir_sessao
    if _dir_sessao is not None:
        shutil.rmtree(_dir_sessao, ignore_errors=True)
        _dir_sessao = None


def dir_sessao():
    """Diretorio da sessao, criado sob demanda."""
    global _dir_sessao
    if _dir_sessao is None or not os.path.isdir(_dir_sessao):
        if _dir_sessao is None:
            varre_antigos()
        _dir_sessao = tempfile.mkdtemp(prefix=PREFIXO)
        atexit.register(limpa_sessao)
    return _dir_sessao


def novo_arquivo(sufixo=""):
    """Caminho de um arquivo novo (ja criado, vazio) no diretorio da sessao."""
    d = dir_sessao()
    fd, caminho = tempfile.mkstemp(suffix=sufixo, dir=d)
    os.close(fd)
    try:
        os.utime(d, None)
    except OSError:
        pass
    return caminho
