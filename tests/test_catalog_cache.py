# -*- coding: utf-8 -*-
"""Testes de force_refresh, janela de 600 s e cache negativo dos catalogos (sem rede)."""

import json
from pathlib import Path

import pytest

pytest.importorskip("qgis.core")

from gisbr.core import catalog, catalog_censo, catalog_v2, downloader
from gisbr.core.downloader import DownloadError

CSV = (
    "geo,year,code,download_path,code_abbrev\n"
    "state,2020,11,https://x/state_2020_simplified.gpkg,RO\n"
).encode()

RELEASES_CENSO = [
    {"tag_name": "v1", "assets": [{
        "name": "2010_tracts_Basico_v0.1.0.parquet",
        "browser_download_url": "https://e/a.parquet", "size": 1}]}
]
LATEST_V2 = {"assets": [{"name": "state_2020_simplified.parquet",
                         "browser_download_url": "https://e/s.parquet"}]}


@pytest.fixture(autouse=True)
def limpo(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(catalog, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(catalog_v2, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(catalog_censo, "cache_dir", lambda: tmp_path)
    for mod, nome in ((catalog, "_METADATA_CACHE"), (catalog_v2, "_METADATA_V2_CACHE"),
                      (catalog_censo, "_CACHE")):
        monkeypatch.setattr(mod, nome, None)
        monkeypatch.setattr(mod, "_ULTIMO_REFRESH", None, raising=False)
        monkeypatch.setattr(mod, "_FALHA_EM", None, raising=False)
    yield


# ------------------------------------------------------------------ 4b
def test_catalog_force_refresh_baixa_de_novo(tmp_path, monkeypatch):
    # Se o unlink do CSV velho falhar (arquivo travado), o fetch reaproveitava
    # o cache: force_refresh precisa chegar ao fetch.
    (tmp_path / "metadata_1.7.0_gpkg.csv").write_bytes(CSV)
    chamadas = []

    def fake(url):
        chamadas.append(url)
        return CSV

    def unlink_falha(self, *a, **k):
        raise OSError("travado")

    monkeypatch.setattr(downloader, "_http_get", fake)
    monkeypatch.setattr(Path, "unlink", unlink_falha)
    catalog.download_metadata(force_refresh=True)
    assert len(chamadas) == 1


def test_catalog_janela_600s(monkeypatch):
    chamadas = []

    def fake(url):
        chamadas.append(url)
        return CSV

    monkeypatch.setattr(downloader, "_http_get", fake)
    catalog.download_metadata(force_refresh=True)
    catalog.download_metadata(force_refresh=True)
    assert len(chamadas) == 1
    # passada a janela, baixa de novo
    t0 = catalog._ULTIMO_REFRESH
    monkeypatch.setattr(catalog, "_ULTIMO_REFRESH", t0 - 601)
    catalog.download_metadata(force_refresh=True)
    assert len(chamadas) == 2


def test_catalog_v2_force_e_janela(monkeypatch):
    chamadas = []

    def fake(url, usar_mirrors=True):
        chamadas.append((url, usar_mirrors))
        return json.dumps(LATEST_V2).encode()

    monkeypatch.setattr(catalog_v2, "fetch_bytes", fake)
    catalog_v2.download_metadata_v2()
    catalog_v2.download_metadata_v2(force_refresh=True)
    assert len(chamadas) == 2
    catalog_v2.download_metadata_v2(force_refresh=True)
    assert len(chamadas) == 2  # janela
    assert all(m is False for _, m in chamadas)


def test_catalog_censo_force_e_janela(monkeypatch):
    chamadas = []

    def fake(url, usar_mirrors=True):
        chamadas.append((url, usar_mirrors))
        return json.dumps(RELEASES_CENSO).encode()

    monkeypatch.setattr(catalog_censo, "fetch_bytes", fake)
    catalog_censo.download_metadata()
    catalog_censo.download_metadata(force_refresh=True)
    assert len(chamadas) == 2
    catalog_censo.download_metadata(force_refresh=True)
    assert len(chamadas) == 2
    assert all(m is False for _, m in chamadas)


# ------------------------------------------------------------------ 6b
def test_catalog_v2_cache_negativo(monkeypatch):
    chamadas = []

    def cai(url, usar_mirrors=True):
        chamadas.append(url)
        raise DownloadError("sem rede")

    monkeypatch.setattr(catalog_v2, "fetch_bytes", cai)
    with pytest.raises(DownloadError):
        catalog_v2.download_metadata_v2()
    with pytest.raises(DownloadError) as exc:
        catalog_v2.download_metadata_v2()
    assert "catalogo indisponivel" in str(exc.value)
    assert len(chamadas) == 1
    # force_refresh ignora o cache negativo
    with pytest.raises(DownloadError):
        catalog_v2.download_metadata_v2(force_refresh=True)
    assert len(chamadas) == 2


def test_catalog_censo_cache_negativo_e_sucesso_limpa(monkeypatch):
    chamadas = []

    def cai(url, usar_mirrors=True):
        chamadas.append(url)
        raise DownloadError("sem rede")

    monkeypatch.setattr(catalog_censo, "fetch_bytes", cai)
    for _ in range(2):
        with pytest.raises(DownloadError):
            catalog_censo.download_metadata()
    assert len(chamadas) == 1
    monkeypatch.setattr(catalog_censo, "fetch_bytes",
                        lambda url, usar_mirrors=True: json.dumps(RELEASES_CENSO).encode())
    catalog_censo.download_metadata(force_refresh=True)
    assert catalog_censo._FALHA_EM is None


def test_catalog_v1_cache_negativo(tmp_path, monkeypatch):
    chamadas = []

    def cai(url):
        chamadas.append(url)
        raise DownloadError("sem rede")

    monkeypatch.setattr(downloader, "_http_get", cai)
    # sem copia embarcada: forca o erro
    monkeypatch.setattr(catalog, "__file__", str(tmp_path / "x.py"))
    with pytest.raises(DownloadError):
        catalog.download_metadata()
    n = len(chamadas)
    assert n >= 1
    with pytest.raises(DownloadError) as exc:
        catalog.download_metadata()
    assert "catalogo indisponivel" in str(exc.value)
    assert len(chamadas) == n
