# -*- coding: utf-8 -*-
"""read_*_v2: codigo nao reconhecido deve falhar, nao devolver tudo (issue #2)."""
import pytest

from qgis.core import (
    QgsFeature, QgsGeometry, QgsPointXY, QgsProcessingContext,
    QgsProcessingException, QgsProcessingFeedback, QgsVectorLayer,
)

from gisbr.algorithms import base_read_v2_algorithm as mod
from gisbr.algorithms.v2_factory import _SPECS, _make_class


def _alg(monkeypatch, geo_token="municipalities"):
    spec = next(s for s in _SPECS if s[0] == geo_token)
    cls = _make_class(*spec)
    layer = QgsVectorLayer(
        "Point?crs=EPSG:4674&field=code_muni:long&field=code_region:long&field=abbrev_state:string(2)",
        "t", "memory")
    feats = []
    for code, uf in ((3106200, "MG"), (3100100, "MG"), (3550308, "SP")):
        f = QgsFeature(layer.fields())
        f.setAttributes([code, 3, uf])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
        feats.append(f)
    layer.dataProvider().addFeatures(feats)

    monkeypatch.setattr(mod.capabilities, "parquet_backend", lambda: "pyarrow")
    monkeypatch.setattr(mod.catalog_v2, "select",
                        lambda *a, **k: [{"file_name": "x", "download_url": "u"}])
    monkeypatch.setattr(mod.downloader, "fetch_v2", lambda *a, **k: "x")
    monkeypatch.setattr(mod.loader_v2, "read_parquet_fields", lambda *a, **k: layer.fields())

    def _le(path, name, filtro=None):
        # imita o loader: filtro=(coluna, valor, "igual") aplicado na leitura
        if not filtro:
            return layer
        col, val, _ = filtro
        filtrada = QgsVectorLayer(
            "Point?crs=EPSG:4674&field=code_muni:long&field=code_region:long"
            "&field=abbrev_state:string(2)", name, "memory")
        filtrada.dataProvider().addFeatures(
            [f for f in layer.getFeatures() if f[col] == val])
        alg._filtradas.append(filtrada)
        return filtrada

    monkeypatch.setattr(mod.loader_v2, "read_parquet_layer", _le)
    cls._years_cache = [2020]
    alg = cls()
    alg._filtradas = []
    alg._layer = layer  # mantem a camada viva
    alg.initAlgorithm({})
    return alg


def _roda(alg, code):
    ctx = QgsProcessingContext()
    fb = QgsProcessingFeedback()
    params = {"YEAR": 0, "CODE": code, "SIMPLIFIED": True, "OUTPUT": "memory:"}
    res = alg.processAlgorithm(params, ctx, fb)
    return ctx.getMapLayer(res["OUTPUT"]).featureCount()  # dentro do escopo do contexto


def test_codigo_nao_reconhecido_levanta_excecao(qgis_app, monkeypatch):
    # "regions" nao tem coluna de sigla: "XX" e "MG" nao geram expressao
    alg = _alg(monkeypatch, "regions")
    with pytest.raises(QgsProcessingException):
        _roda(alg, "XX")
    with pytest.raises(QgsProcessingException):
        _roda(alg, "MG")


def test_codigo_valido_continua_filtrando(qgis_app, monkeypatch):
    alg = _alg(monkeypatch)
    assert _roda(alg, "3106200") == 1
    assert _roda(alg, "MG") == 2
    assert _roda(alg, "all") == 3


def _espia(monkeypatch, alg):
    chamadas = []
    original = mod.loader_v2.read_parquet_layer

    def espia(path, name, filtro=None):
        chamadas.append(filtro)
        return original(path, name, filtro=filtro)

    monkeypatch.setattr(mod.loader_v2, "read_parquet_layer", espia)
    return chamadas


def test_filtro_vai_para_a_leitura_e_nao_ha_filtro_pos_merge(qgis_app, monkeypatch):
    alg = _alg(monkeypatch)
    chamadas = _espia(monkeypatch, alg)
    assert _roda(alg, "31") == 2
    assert chamadas == [("abbrev_state", "MG", "igual")]


def test_codigo_7_digitos_vira_code_muni_numerico(qgis_app, monkeypatch):
    alg = _alg(monkeypatch)
    chamadas = _espia(monkeypatch, alg)
    assert _roda(alg, "3106200") == 1
    assert chamadas == [("code_muni", 3106200, "igual")]
    assert isinstance(chamadas[0][1], int)


def test_all_nao_passa_filtro(qgis_app, monkeypatch):
    alg = _alg(monkeypatch)
    chamadas = _espia(monkeypatch, alg)
    assert _roda(alg, "all") == 3
    assert chamadas == [None]


def test_codigo_invalido_nao_chama_read_parquet_layer(qgis_app, monkeypatch):
    alg = _alg(monkeypatch, "regions")
    chamadas = _espia(monkeypatch, alg)
    with pytest.raises(QgsProcessingException):
        _roda(alg, "XX")
    assert chamadas == []


def test_filter_spec_e_expression_coerentes(qgis_app, monkeypatch):
    alg = _alg(monkeypatch)
    f = alg._layer.fields()
    assert alg._filter_spec(f, "MG") == ("abbrev_state", "MG")
    assert alg._filter_expression(f, "MG") == '"abbrev_state" = \'MG\''
    assert alg._filter_expression(f, "3106200") == '"code_muni" = 3106200'
    assert alg._filter_spec(f, "all") is None
