# -*- coding: utf-8 -*-
"""Testes do downloader: assinatura, cache, force e fetch_bytes (sem rede)."""

import pytest

pytest.importorskip("qgis.core")

from gisbr.core import downloader
from gisbr.core.downloader import DownloadError

HTML = b"<!DOCTYPE html><html><body>Login</body></html>"
GPKG = b"SQLite format 3\x00" + b"\x00" * 100
PARQUET = b"PAR1" + b"\x01" * 50 + b"PAR1"


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader, "cache_dir", lambda: tmp_path)
    return tmp_path


class FakeFeedback:
    def __init__(self):
        self.infos = []
        self.warnings = []

    def pushInfo(self, msg):
        self.infos.append(msg)

    def pushWarning(self, msg):
        self.warnings.append(msg)


# ------------------------------------------------------------------ item 7
def test_html_200_para_gpkg_nao_e_gravado_e_cai_no_proximo_mirror(cache, monkeypatch):
    respostas = {"http://a/x.gpkg": HTML, "http://b/x.gpkg": GPKG}
    chamadas = []

    def fake(url):
        chamadas.append(url)
        return respostas[url]

    monkeypatch.setattr(downloader, "_http_get", fake)
    path = downloader._fetch_to_cache("x.gpkg", ["http://a/x.gpkg", "http://b/x.gpkg"])
    assert chamadas == ["http://a/x.gpkg", "http://b/x.gpkg"]
    assert path.read_bytes() == GPKG


def test_html_em_todos_os_mirrors_levanta_e_nao_grava(cache, monkeypatch):
    monkeypatch.setattr(downloader, "_http_get", lambda url: HTML)
    with pytest.raises(DownloadError) as exc:
        downloader._fetch_to_cache("x.gpkg", ["http://a/x.gpkg"])
    assert "conteudo invalido" in str(exc.value)
    assert not (cache / "x.gpkg").exists()
    assert list(cache.iterdir()) == []


def test_parquet_valido_e_gravado(cache, monkeypatch):
    monkeypatch.setattr(downloader, "_http_get", lambda url: PARQUET)
    path = downloader._fetch_to_cache("x.parquet", ["http://a/x.parquet"])
    assert path.read_bytes() == PARQUET


def test_parquet_truncado_e_rejeitado(cache, monkeypatch):
    monkeypatch.setattr(downloader, "_http_get", lambda url: b"PAR1" + b"\x01" * 50)
    with pytest.raises(DownloadError):
        downloader._fetch_to_cache("x.parquet", ["http://a/x.parquet"])


def test_assinatura_ok_por_extensao():
    ok = downloader._assinatura_ok
    assert ok("a.GPKG", GPKG)
    assert not ok("a.gpkg", b"hello")
    assert ok("a.zip", b"PK\x03\x04abc")
    assert ok("a.zip", b"PK\x05\x06" + b"\x00" * 18)
    assert not ok("a.zip", HTML)
    assert ok("a.csv", b"a,b\n1,2\n")
    assert not ok("a.csv", b"\xef\xbb\xbf  \n<html><body>")
    assert ok("a.json", b'{"a": 1}')
    assert not ok("a.json", b"{nao e json")
    assert not ok("a.geojson", HTML)


def test_cache_envenenado_e_descartado_e_rebaixado(cache, monkeypatch):
    (cache / "x.gpkg").write_bytes(HTML)
    monkeypatch.setattr(downloader, "_http_get", lambda url: GPKG)
    fb = FakeFeedback()
    path = downloader._fetch_to_cache("x.gpkg", ["http://a/x.gpkg"], feedback=fb)
    assert path.read_bytes() == GPKG
    assert any("x.gpkg" in i for i in fb.infos)


def test_cache_valido_nao_rede(cache, monkeypatch):
    (cache / "x.gpkg").write_bytes(GPKG)

    def boom(url):
        raise AssertionError("rede")

    monkeypatch.setattr(downloader, "_http_get", boom)
    assert downloader._fetch_to_cache("x.gpkg", ["http://a/x.gpkg"]).read_bytes() == GPKG


# ------------------------------------------------------------------ item 4a
def test_force_rebaixa_mesmo_com_cache(cache, monkeypatch):
    (cache / "x.gpkg").write_bytes(GPKG)
    novo = GPKG + b"novo"
    monkeypatch.setattr(downloader, "_http_get", lambda url: novo)
    path = downloader._fetch_to_cache("x.gpkg", ["http://a/x.gpkg"], force=True)
    assert path.read_bytes() == novo


def test_force_rede_caida_mantem_copia_e_avisa(cache, monkeypatch):
    (cache / "x.gpkg").write_bytes(GPKG)

    def cai(url):
        raise DownloadError("sem rede")

    monkeypatch.setattr(downloader, "_http_get", cai)
    fb = FakeFeedback()
    path = downloader._fetch_to_cache("x.gpkg", ["http://a/x.gpkg"], feedback=fb, force=True)
    assert path.read_bytes() == GPKG
    assert len(fb.warnings) == 1


def test_force_rede_caida_sem_copia_levanta(cache, monkeypatch):
    def cai(url):
        raise DownloadError("sem rede")

    monkeypatch.setattr(downloader, "_http_get", cai)
    with pytest.raises(DownloadError):
        downloader._fetch_to_cache("x.gpkg", ["http://a/x.gpkg"], force=True)


def test_fetch_wrappers_repassam_force(monkeypatch):
    vistos = []

    def fake(file_id, urls, feedback=None, force=False):
        vistos.append((file_id, force))
        return "p"

    monkeypatch.setattr(downloader, "_fetch_to_cache", fake)
    downloader.fetch("http://a/b/x.gpkg", force=True)
    downloader.fetch_v2("y.parquet", "http://a/y.parquet", force=True)
    downloader.fetch_asset("z.parquet", "http://a/z.parquet", force=True)
    downloader.fetch("http://a/b/x.gpkg")
    assert vistos == [("x.gpkg", True), ("y.parquet", True), ("z.parquet", True), ("x.gpkg", False)]


# ------------------------------------------------------------------ item 6a
def test_fetch_bytes_sem_mirrors_chama_uma_vez(monkeypatch):
    chamadas = []

    def cai(url):
        chamadas.append(url)
        raise DownloadError("x")

    monkeypatch.setattr(downloader, "_http_get", cai)
    with pytest.raises(DownloadError):
        downloader.fetch_bytes("https://api.github.com/repos/a/b/releases", usar_mirrors=False)
    assert len(chamadas) == 1
    chamadas.clear()
    with pytest.raises(DownloadError):
        downloader.fetch_bytes("https://api.github.com/repos/a/b/releases")
    assert len(chamadas) > 1
