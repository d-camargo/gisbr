# -*- coding: utf-8 -*-
"""Diretorio de sessao de temporarios (Lote C3). Stdlib apenas."""
import os
import tempfile
import time

import pytest

from gisbr.core import tempfiles


@pytest.fixture
def tmp_base(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(tempfiles, "_dir_sessao", None)
    yield tmp_path
    tempfiles.limpa_sessao()


def test_arquivo_fica_no_diretorio_da_sessao(tmp_base):
    caminho = tempfiles.novo_arquivo(".geojson")
    assert caminho.endswith(".geojson")
    assert os.path.dirname(caminho) == tempfiles.dir_sessao()
    assert os.path.dirname(tempfiles.dir_sessao()) == str(tmp_base)
    assert os.path.basename(tempfiles.dir_sessao()).startswith("gisbr_")
    assert tempfiles.dir_sessao() == tempfiles.dir_sessao()


def test_limpa_sessao_remove_diretorio(tmp_base):
    caminho = tempfiles.novo_arquivo(".geojson")
    d = tempfiles.dir_sessao()
    tempfiles.limpa_sessao()
    assert not os.path.exists(d)
    assert not os.path.exists(caminho)


def test_varredura_remove_velho_e_preserva_novo(tmp_base):
    velho = tmp_base / "gisbr_velho"
    velho.mkdir()
    (velho / "x.geojson").write_text("{}")
    antigo = time.time() - (7 * 24 + 1) * 3600
    os.utime(velho, (antigo, antigo))
    novo = tmp_base / "gisbr_novo"
    novo.mkdir()
    outro = tmp_base / "outro_velho"
    outro.mkdir()
    os.utime(outro, (antigo, antigo))
    tempfiles.novo_arquivo(".geojson")  # primeira criacao dispara a varredura
    assert not velho.exists()
    assert novo.exists()
    assert outro.exists()


def test_varredura_preserva_dir_de_6_dias(tmp_base):
    recente = tmp_base / "gisbr_seis_dias"
    recente.mkdir()
    t = time.time() - 6 * 24 * 3600
    os.utime(recente, (t, t))
    tempfiles.novo_arquivo(".geojson")
    assert recente.exists()


def test_novo_arquivo_toca_o_diretorio_da_sessao(tmp_base):
    tempfiles.novo_arquivo(".a")
    d = tempfiles.dir_sessao()
    t = time.time() - 3 * 24 * 3600
    os.utime(d, (t, t))
    tempfiles.novo_arquivo(".b")
    assert os.path.getmtime(d) > time.time() - 60
