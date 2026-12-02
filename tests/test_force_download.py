# -*- coding: utf-8 -*-
"""FORCE_DOWNLOAD nos algoritmos e force no painel (item 4c/4d), sem rede."""

import sys
import types

import pytest

pytest.importorskip("qgis.core")

from qgis.core import (
    QgsFeature, QgsGeometry, QgsPointXY, QgsProcessingContext,
    QgsProcessingFeedback, QgsProcessingParameterDefinition, QgsVectorLayer,
)

from gisbr.algorithms import base_read_algorithm as mod_v1
from gisbr.algorithms import base_read_v2_algorithm as mod_v2
from gisbr.algorithms import join_censo as mod_censo
from gisbr.algorithms.v2_factory import _SPECS, _make_class
from gisbr.core import catalog, diagnostico

ADV = QgsProcessingParameterDefinition.Flag.FlagAdvanced


def _layer():
    layer = QgsVectorLayer(
        "Point?crs=EPSG:4674&field=code_muni:long&field=abbrev_state:string(2)", "t", "memory")
    f = QgsFeature(layer.fields())
    f.setAttributes([3106200, "MG"])
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
    layer.dataProvider().addFeatures([f])
    return layer


def _v2_alg(monkeypatch):
    spec = next(s for s in _SPECS if s[0] == "municipalities")
    cls = _make_class(*spec)
    layer = _layer()
    monkeypatch.setattr(mod_v2.capabilities, "parquet_backend", lambda: "pyarrow")
    monkeypatch.setattr(mod_v2.catalog_v2, "select",
                        lambda *a, **k: [{"file_name": "x", "download_url": "u"}])
    monkeypatch.setattr(mod_v2.loader_v2, "read_parquet_layer", lambda *a, **k: layer)
    cls._years_cache = [2020]
    alg = cls()
    alg._layer = layer
    alg.initAlgorithm({})
    return alg


def test_v2_param_force_download_avancado(qgis_app, monkeypatch):
    alg = _v2_alg(monkeypatch)
    p = alg.parameterDefinition("FORCE_DOWNLOAD")
    assert p is not None
    assert p.defaultValue() is False
    assert p.flags() & ADV


@pytest.mark.parametrize("force", [False, True])
def test_v2_force_passa_ao_fetch_e_refresca_catalogo(qgis_app, monkeypatch, force):
    alg = _v2_alg(monkeypatch)
    vistos = {}
    refresh = []
    monkeypatch.setattr(mod_v2.downloader, "fetch_v2",
                        lambda *a, **k: vistos.update(k) or "x")
    monkeypatch.setattr(mod_v2.catalog_v2, "download_metadata_v2",
                        lambda force_refresh=False: refresh.append(force_refresh))
    params = {"YEAR": 0, "CODE": "all", "SIMPLIFIED": True, "OUTPUT": "memory:"}
    if force:
        params["FORCE_DOWNLOAD"] = True
    alg.processAlgorithm(params, QgsProcessingContext(), QgsProcessingFeedback())
    assert vistos.get("force") is force
    assert (True in refresh) is force


def _v1_alg(monkeypatch):
    from gisbr.algorithms.read_state import ReadState
    layer = _layer()
    monkeypatch.setattr(mod_v1.catalog, "select",
                        lambda *a, **k: [{"download_path": "http://x/a.gpkg", "code": "", "code_abbrev": ""}])
    monkeypatch.setattr(mod_v1.loader, "load_layer", lambda *a, **k: layer)
    ReadState._years_cache = [2020]
    alg = ReadState()
    alg._layer = layer
    alg.initAlgorithm({})
    return alg


def test_v1_param_force_download_avancado(qgis_app, monkeypatch):
    alg = _v1_alg(monkeypatch)
    p = alg.parameterDefinition("FORCE_DOWNLOAD")
    assert p is not None and p.defaultValue() is False
    assert p.flags() & ADV


@pytest.mark.parametrize("force", [False, True])
def test_v1_force_passa_ao_fetch_e_refresca_catalogo(qgis_app, monkeypatch, force):
    from gisbr.core import downloader
    alg = _v1_alg(monkeypatch)
    vistos = {}
    refresh = []
    monkeypatch.setattr(downloader, "fetch", lambda *a, **k: vistos.update(k) or "x")
    monkeypatch.setattr(mod_v1.catalog, "download_metadata",
                        lambda force_refresh=False, feedback=None: refresh.append(force_refresh))
    params = {"YEAR": 0, "CODE": "all", "SIMPLIFIED": True, "OUTPUT": "memory:"}
    if force:
        params["FORCE_DOWNLOAD"] = True
    alg.processAlgorithm(params, QgsProcessingContext(), QgsProcessingFeedback())
    assert vistos.get("force") is force
    assert (True in refresh) is force


def test_join_censo_param_e_force(qgis_app, monkeypatch):
    alg = mod_censo.JoinCenso()
    alg._years, alg._datasets = [2010], ["Basico"]
    alg.initAlgorithm({})
    p = alg.parameterDefinition("FORCE_DOWNLOAD")
    assert p is not None and p.defaultValue() is False
    assert p.flags() & ADV

    visto = {}
    refresh = []
    monkeypatch.setattr(mod_censo.capabilities, "parquet_backend", lambda: "pyarrow")
    monkeypatch.setattr(mod_censo.catalog_censo, "download_metadata",
                        lambda force_refresh=False: refresh.append(force_refresh))

    def fake_anexar(layer, ano, datasets, **kw):
        visto.update(kw)
        raise mod_censo.CensoJoinError("parar aqui")

    monkeypatch.setattr(mod_censo.censo_join, "anexar_censo", fake_anexar)
    tracts = QgsVectorLayer("Polygon?crs=EPSG:4674&field=code_tract:string", "t", "memory")
    monkeypatch.setattr(alg, "parameterAsVectorLayer", lambda *a, **k: tracts)
    from qgis.core import QgsProcessingException
    with pytest.raises(QgsProcessingException):
        alg.processAlgorithm({"YEAR": 0, "DATASET": 0, "FORCE_DOWNLOAD": True},
                             QgsProcessingContext(), QgsProcessingFeedback())
    assert visto.get("force") is True
    assert True in refresh


# ------------------------------------------------------------------ 4d
def _mock_processing(monkeypatch, chamadas):
    def mock_run(algo, params, **kw):
        chamadas.append(dict(params))
        return {"OUTPUT": "mem"}

    mock_proc = types.ModuleType("processing")
    mock_proc.run = mock_run
    monkeypatch.setitem(sys.modules, "processing", mock_proc)
    monkeypatch.setattr(diagnostico, "_resolve_out", lambda out, name: _layer())


S = {"id": "geobr_municipios", "protocolo": "geobr", "algo": "read_municipality", "recorte": "code"}


@pytest.mark.parametrize("force", [False, True])
def test_carrega_geobr_force_vai_para_params(qgis_app, monkeypatch, force):
    chamadas = []
    _mock_processing(monkeypatch, chamadas)
    diagnostico._carrega_geobr(S, "3106200", "x", force=force)
    assert chamadas[0]["FORCE_DOWNLOAD"] is force


def test_carrega_geobr_force_no_caminho_do_recorte(qgis_app, monkeypatch):
    from gisbr.core import recorte as recorte_mod
    capt = {}

    def fake(rec, feedback=None, algo=None, extra_params=None):
        capt.update(extra_params)
        return _layer()

    monkeypatch.setattr(recorte_mod, "camada_do_recorte", fake)
    _mock_processing(monkeypatch, [])
    diagnostico._carrega_geobr(S, ["3106200", "3106705"], "x", force=True)
    assert capt["FORCE_DOWNLOAD"] is True


def test_busca_camada_repassa_force_ao_geobr(qgis_app, monkeypatch):
    vistos = {}
    monkeypatch.setattr(diagnostico, "_carrega_geobr",
                        lambda *a, **k: vistos.update(k))
    diagnostico._busca_camada(S, "x", "MG", None, False, None, "3106200", "g.gpkg", force=True)
    assert vistos.get("force") is True


def test_anexar_censo_repassa_force_ao_fetch_asset(qgis_app, monkeypatch):
    from gisbr.core import catalog_censo, censo_join, downloader, loader_v2
    monkeypatch.setitem(sys.modules, "processing", types.ModuleType("processing"))
    monkeypatch.setattr(censo_join.capabilities, "parquet_backend", lambda: "pyarrow")
    monkeypatch.setattr(catalog_censo, "select",
                        lambda a, d: {"file_name": "f.parquet", "download_url": "u"})
    vistos = {}
    monkeypatch.setattr(downloader, "fetch_asset",
                        lambda n, u, feedback=None, force=False: vistos.update(force=force) or "p")
    monkeypatch.setattr(loader_v2, "read_parquet_layer", lambda *a, **k: None)
    tracts = QgsVectorLayer("Polygon?crs=EPSG:4674&field=code_tract:string", "t", "memory")
    try:
        censo_join.anexar_censo(tracts, 2010, ["Basico"], force=True)
    except Exception:
        pass
    assert vistos.get("force") is True
