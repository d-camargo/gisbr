# -*- coding: utf-8 -*-
"""Testes das extensoes do motor do diagnostico para o censo (D4, D6, D8, D9)."""

import sys
import types
from datetime import date
import pytest

pytest.importorskip("qgis.core")

from qgis.core import QgsVectorLayer, QgsProject, QgsFeature, QgsGeometry, QgsPointXY
from gisbr.core import catalog, diagnostico, osm_pipeline
from gisbr.core.censo_join import CensoJoinError


def create_nonempty_mem_layer():
    lyr = QgsVectorLayer("Point?crs=EPSG:4674", "dummy", "memory")
    dp = lyr.dataProvider()
    f = QgsFeature()
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
    dp.addFeatures([f])
    lyr.updateExtents()
    return lyr


def test_carrega_geobr_ano_valido_e_invalido(monkeypatch):
    monkeypatch.setattr(catalog, "available_years", lambda geo: [2000, 2010, 2022])

    captured_params = {}

    def mock_run(algo, params):
        captured_params.update(params)
        return {"OUTPUT": "mem_layer"}

    mock_proc = types.ModuleType("processing")
    mock_proc.run = mock_run
    monkeypatch.setitem(sys.modules, "processing", mock_proc)

    mem_layer = create_nonempty_mem_layer()

    monkeypatch.setattr(diagnostico, "_resolve_out", lambda out, name: mem_layer)

    s = {"id": "geobr_setores", "protocolo": "geobr", "algo": "read_census_tract", "recorte": "code"}

    # Ano valido -> passa "YEAR": idx
    layer = diagnostico._carrega_geobr(s, "3106200", "geobr_setores_3106200", ano=2010)
    assert captured_params.get("YEAR") == 1
    assert not hasattr(layer, "ano_invalido_msg")

    # Ano invalido -> nao passa "YEAR", anexa ano_invalido_msg
    captured_params.clear()
    layer_inv = diagnostico._carrega_geobr(s, "3106200", "geobr_setores_3106200", ano=1990)
    assert "YEAR" not in captured_params
    assert hasattr(layer_inv, "ano_invalido_msg")
    assert "1990" in layer_inv.ano_invalido_msg


def test_carregar_fontes_skip_msg_d9(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test.gpkg")

    # Mock layers_existentes to pretend layer already exists
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: {"geobr_setores_3106200"})

    res = diagnostico.carregar_fontes(["geobr_setores"], 3106200, "Contagem", None, gpkg)
    assert len(res["pulou"]) == 1
    sid, msg = res["pulou"][0]
    assert sid == "geobr_setores"
    assert "Atualizar bases já baixadas" in msg


def test_carregar_fontes_censo_backend_ausente_d6(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test.gpkg")
    mem_layer = create_nonempty_mem_layer()

    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())
    monkeypatch.setattr(diagnostico, "_busca_camada", lambda *args, **kwargs: mem_layer)
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)

    orig_qgs_vl = QgsVectorLayer
    def mock_qgs_vl(uri, name, provider):
        if uri.startswith(gpkg):
            return mem_layer
        return orig_qgs_vl(uri, name, provider)

    monkeypatch.setattr(diagnostico, "QgsVectorLayer", mock_qgs_vl)

    def mock_anexar_censo(*args, **kwargs):
        raise CensoJoinError("Backend Parquet nao instalado.")

    monkeypatch.setattr(diagnostico.censo_join, "anexar_censo", mock_anexar_censo)

    logs = []
    class DummyFeedback:
        def pushInfo(self, msg):
            logs.append(msg)

    # Calling with feedback=None should survive without error
    res_no_fb = diagnostico.carregar_fontes(
        ["geobr_setores"], 3106200, "Contagem", None, gpkg,
        censo_ano=2010, censo_datasets=("Basico",)
    )
    assert "geobr_setores" in res_no_fb["ok"]

    # Calling with feedback should record the warning log
    res_fb = diagnostico.carregar_fontes(
        ["geobr_setores"], 3106200, "Contagem", None, gpkg,
        feedback=DummyFeedback(), censo_ano=2010, censo_datasets=("Basico",)
    )
    assert "geobr_setores" in res_fb["ok"]
    assert any("Backend Parquet nao instalado" in m for m in logs)


def test_diagnostico_dock_censo_ui(qgis_app, monkeypatch):
    if qgis_app is None:
        pytest.skip("qgis app not available")

    from qgis.PyQt.QtCore import QSettings, Qt
    from gisbr.gui.diagnostico_dock import DiagnosticoDock

    qs = QSettings()
    qs.remove("gisbr/censo_ano")
    qs.remove("gisbr/censo_datasets")

    dock = DiagnosticoDock(iface=None)
    dock.visibilityChanged.emit(True)  # catalogo do censo e carregado ao mostrar
    assert hasattr(dock, "grp_censo")
    assert dock.grp_censo.isCheckable()
    assert not dock.grp_censo.isChecked()

    assert dock.cmb_censo_ano.count() > 0
    checked_ds = dock._get_checked_censo_datasets()
    assert "Basico" in checked_ds

    dock.grp_censo.setChecked(True)
    if dock.cmb_censo_ano.count() > 1:
        dock.cmb_censo_ano.setCurrentIndex(0)
        assert "Basico" in dock._get_checked_censo_datasets()

    saved_ano = qs.value("gisbr/censo_ano")
    saved_ds = qs.value("gisbr/censo_datasets")
    assert saved_ano is not None
    assert "Basico" in (saved_ds if isinstance(saved_ds, list) else [saved_ds])

    # Test tab Censo enabled/disabled & tooltip (D3)
    from gisbr.gui.diagnostico_dock import TAB_CENSO, TAB_LOG
    assert not dock.tabs.isTabEnabled(TAB_CENSO)
    assert "Select 'Setores censitarios" in dock.tabs.tabToolTip(TAB_CENSO)

    # Find and check geobr_setores item -> enables tab Censo
    setores_item = None
    for i in range(dock.tree.topLevelItemCount()):
        parent = dock.tree.topLevelItem(i)
        for j in range(parent.childCount()):
            child = parent.child(j)
            if child.data(0, Qt.ItemDataRole.UserRole) == "geobr_setores":
                setores_item = child
                break

    assert setores_item is not None
    setores_item.setCheckState(0, Qt.CheckState.Checked)
    assert dock.tabs.isTabEnabled(TAB_CENSO)
    assert dock.tabs.tabToolTip(TAB_CENSO) == ""
    setores_item.setCheckState(0, Qt.CheckState.Unchecked)
    assert not dock.tabs.isTabEnabled(TAB_CENSO)

    captured_calls = []
    def mock_carregar_fontes(*args, **kwargs):
        captured_calls.append((args, kwargs))
        return {"ok": [], "falhou": [], "pulou": []}

    monkeypatch.setattr(diagnostico, "carregar_fontes", mock_carregar_fontes)
    dock.ed_muni.setText("3106200")
    dock.ed_gpkg.setText("/tmp/dummy.gpkg")

    for i in range(dock.tree.topLevelItemCount()):
        parent = dock.tree.topLevelItem(i)
        for j in range(parent.childCount()):
            child = parent.child(j)
            sid = child.data(0, Qt.ItemDataRole.UserRole)
            if sid and sid != "geobr_setores":
                child.setCheckState(0, Qt.CheckState.Checked)
                break

    dock._munis = {"3106200": ("Belo Horizonte", (0, 0, 1, 1))}
    dock._on_carregar()

    assert "Notice: the Census option only applies to census tracts" in dock.txt_log.toPlainText()
    assert len(captured_calls) == 1
    assert captured_calls[0][1].get("censo_ano") is not None
    assert "Basico" in captured_calls[0][1].get("censo_datasets", ())


def test_diagnostico_dock_censo_catalog_fallback(qgis_app, monkeypatch):
    if qgis_app is None:
        pytest.skip("qgis app not available")

    from gisbr.gui.diagnostico_dock import DiagnosticoDock
    from gisbr.core import catalog_censo

    def mock_available_years():
        raise RuntimeError("Network offline")

    monkeypatch.setattr(catalog_censo, "available_years", mock_available_years)

    dock = DiagnosticoDock(iface=None)
    dock.visibilityChanged.emit(True)  # catalogo do censo e carregado ao mostrar
    assert "Failed to load censobr catalog" in dock.txt_log.toPlainText()
    assert dock.cmb_censo_ano.count() == 3
    assert dock.cmb_censo_ano.itemText(0) == "2000"
    assert dock.cmb_censo_ano.itemText(1) == "2010"
    assert dock.cmb_censo_ano.itemText(2) == "2022"


def test_usou_bbox_ibge_tabular():
    assert diagnostico._usou_bbox({"protocolo": "ibge_tabular"}, True) is False


def test_carregar_fontes_ibge_tabular_sucesso(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_agro.gpkg")

    muni_layer = create_nonempty_mem_layer()
    monkeypatch.setattr(diagnostico.agro_pipeline, "_municipio_poligono", lambda code, name=None: muni_layer)

    tbl_layer = QgsVectorLayer(
        "None?field=var_id:string&field=var_nome:string&field=unidade:string&field=produto:string&field=periodo:string&field=valor:double",
        "tbl", "memory"
    )
    dp = tbl_layer.dataProvider()
    f = QgsFeature(tbl_layer.fields())
    f.setAttributes(["109", "Área colhida", "Hectares", "Milho em grão", "2023", 1500.0])
    dp.addFeatures([f])
    tbl_layer.updateExtents()

    monkeypatch.setattr(diagnostico.ibge_agregados, "fetch_layer", lambda *args, **kwargs: tbl_layer)
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)

    orig_qgs_vl = QgsVectorLayer
    def mock_qgs_vl(uri, name, provider):
        if uri.startswith(gpkg):
            return muni_layer
        return orig_qgs_vl(uri, name, provider)

    monkeypatch.setattr(diagnostico, "QgsVectorLayer", mock_qgs_vl)

    res = diagnostico.carregar_fontes(["ibge_pam_temporarias"], 3106200, "Belo Horizonte", None, gpkg)
    assert "ibge_pam_temporarias" in res["ok"]
    assert len(res["falhou"]) == 0
    assert len(res["pulou"]) == 0


def test_carregar_fontes_ibge_tabular_sem_dado(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_agro_empty.gpkg")

    muni_layer = create_nonempty_mem_layer()
    monkeypatch.setattr(diagnostico.agro_pipeline, "_municipio_poligono", lambda code, name=None: muni_layer)

    tbl_layer = QgsVectorLayer(
        "None?field=var_id:string&field=var_nome:string&field=unidade:string&field=produto:string&field=periodo:string&field=valor:double",
        "tbl", "memory"
    )
    dp = tbl_layer.dataProvider()
    f = QgsFeature(tbl_layer.fields())
    f.setAttributes(["109", "Área colhida", "Hectares", "Milho em grão", "2023", None])
    dp.addFeatures([f])
    tbl_layer.updateExtents()

    monkeypatch.setattr(diagnostico.ibge_agregados, "fetch_layer", lambda *args, **kwargs: tbl_layer)
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())

    res = diagnostico.carregar_fontes(["ibge_pam_temporarias"], 3106200, "Belo Horizonte", None, gpkg)
    assert len(res["ok"]) == 0
    assert len(res["falhou"]) == 0
    assert len(res["pulou"]) == 1
    sid, msg = res["pulou"][0]
    assert sid == "ibge_pam_temporarias"
    assert "descartados" in msg or "sem valor" in msg or "sem produto" in msg


def test_carregar_fontes_ibge_tabular_rm_passa_lista_de_codes(tmp_path, monkeypatch):
    """D9: em modo RM o conector recebe a LISTA de códigos (localidades=N6[a,b,c]),
    nunca o sufixo 'rm<id>' — e a camada se chama <id>_rm<id>."""
    gpkg = str(tmp_path / "test_agro_rm.gpkg")

    muni_layer = create_nonempty_mem_layer()
    monkeypatch.setattr(diagnostico.agro_pipeline, "_municipio_poligono", lambda code, name=None: muni_layer)

    tbl_layer = QgsVectorLayer(
        "None?field=code_muni:string&field=var_id:string&field=var_nome:string&field=unidade:string&field=produto:string&field=periodo:string&field=valor:double",
        "tbl", "memory"
    )
    dp = tbl_layer.dataProvider()
    for code, valor in (("3106200", 100.0), ("3106705", 250.0)):
        f = QgsFeature(tbl_layer.fields())
        f.setAttributes([code, "109", "Área colhida", "Hectares", "Milho em grão", "2023", valor])
        dp.addFeatures([f])
    tbl_layer.updateExtents()

    capturas = []
    def mock_fetch(agregado, codes, layer_name, **kwargs):
        capturas.append((agregado, codes, layer_name))
        return tbl_layer
    monkeypatch.setattr(diagnostico.ibge_agregados, "fetch_layer", mock_fetch)
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)

    orig_qgs_vl = QgsVectorLayer
    def mock_qgs_vl(uri, name, provider):
        if uri.startswith(gpkg):
            return muni_layer
        return orig_qgs_vl(uri, name, provider)

    monkeypatch.setattr(diagnostico, "QgsVectorLayer", mock_qgs_vl)

    recorte = Recorte.de_rm("04501", "Região Metropolitana de Belo Horizonte",
                            ["3106200", "3106705"], nomes=["Belo Horizonte", "Betim"])
    res = diagnostico.carregar_fontes(["ibge_pam_temporarias"], None, None, None, gpkg,
                                      recorte=recorte)
    assert "ibge_pam_temporarias" in res["ok"]
    assert len(capturas) == 1
    _agregado, codes_enviados, layer_name = capturas[0]
    assert list(codes_enviados) == ["3106200", "3106705"]
    assert layer_name == "ibge_pam_temporarias_rm04501"


def test_carregar_fontes_zip_remoto_indisponivel(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_zip_indisp.gpkg")
    source_indisp = {
        "id": "teste_zip_indisponivel",
        "protocolo": "zip_remoto",
        "indisponivel": "Host app.anm.gov.br indisponível (connection timed out)",
        "origem_url": "https://app.anm.gov.br/",
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_indisp])
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())

    def mock_fetch_layer(*args, **kwargs):
        pytest.fail("zip_remoto.fetch_layer nao deveria ser chamado para fonte indisponivel")

    monkeypatch.setattr(diagnostico.zip_remoto, "fetch_layer", mock_fetch_layer)

    res = diagnostico.carregar_fontes(["teste_zip_indisponivel"], 3106200, "Belo Horizonte", None, gpkg)

    assert len(res["ok"]) == 0
    assert len(res["falhou"]) == 0
    assert len(res["pulou"]) == 1
    sid, msg = res["pulou"][0]
    assert sid == "teste_zip_indisponivel"
    assert "Host app.anm.gov.br indisponível" in msg
    assert "https://app.anm.gov.br/" in msg


def test_carregar_fontes_zip_remoto_feliz(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_zip_feliz.gpkg")
    source_feliz = {
        "id": "teste_zip_feliz",
        "protocolo": "zip_remoto",
        "url": "https://exemplo.gov.br/dados.zip",
        "subset": "FASE = 'LAVRA'",
        "srs": "EPSG:4674",
        "filtro": {"tipo": "bbox"},
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_feliz])
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())

    mem_layer = create_nonempty_mem_layer()
    fetch_calls = []

    def mock_fetch_layer(url, layer_name, srs="EPSG:4674", subset=None, feedback=None, cache_id=None, refresh=False):
        fetch_calls.append({
            "url": url, "layer_name": layer_name, "srs": srs, "subset": subset,
            "cache_id": cache_id, "refresh": refresh,
        })
        return mem_layer

    monkeypatch.setattr(diagnostico.zip_remoto, "fetch_layer", mock_fetch_layer)

    muni_layer = create_nonempty_mem_layer()
    monkeypatch.setattr(diagnostico, "_municipio_poligono", lambda code: muni_layer)
    monkeypatch.setattr(diagnostico, "_recorta_poligono", lambda layer, poly, name: layer)
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)

    orig_qgs_vl = QgsVectorLayer
    def mock_qgs_vl(uri, name, provider):
        if uri.startswith(gpkg):
            return mem_layer
        return orig_qgs_vl(uri, name, provider)

    monkeypatch.setattr(diagnostico, "QgsVectorLayer", mock_qgs_vl)

    res = diagnostico.carregar_fontes(["teste_zip_feliz"], 3106200, "Belo Horizonte", None, gpkg)

    assert "teste_zip_feliz" in res["ok"]
    assert len(res["falhou"]) == 0
    assert len(res["pulou"]) == 0

    assert len(fetch_calls) == 1
    assert fetch_calls[0]["url"] == "https://exemplo.gov.br/dados.zip"
    assert fetch_calls[0]["subset"] == "FASE = 'LAVRA'"
    assert fetch_calls[0]["cache_id"] is None
    assert fetch_calls[0]["refresh"] is False


def test_carregar_fontes_zip_remoto_repassa_cache_id_e_force(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_zip_params.gpkg")
    source = {
        "id": "teste_zip_params",
        "protocolo": "zip_remoto",
        "url": "https://exemplo.gov.br/dados.zip",
        "cache_id": "anm_sigmine_lavra",
        "subset": "FASE = 'LAVRA'",
        "srs": "EPSG:4674",
        "filtro": {"tipo": "bbox"},
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source])
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())

    mem_layer = create_nonempty_mem_layer()
    fetch_calls = []

    def mock_fetch_layer(url, layer_name, srs="EPSG:4674", subset=None, feedback=None, cache_id=None, refresh=False):
        fetch_calls.append({
            "url": url, "layer_name": layer_name, "srs": srs, "subset": subset,
            "cache_id": cache_id, "refresh": refresh,
        })
        return mem_layer

    monkeypatch.setattr(diagnostico.zip_remoto, "fetch_layer", mock_fetch_layer)

    muni_layer = create_nonempty_mem_layer()
    monkeypatch.setattr(diagnostico, "_municipio_poligono", lambda code: muni_layer)
    monkeypatch.setattr(diagnostico, "_recorta_poligono", lambda layer, poly, name: layer)
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)

    orig_qgs_vl = QgsVectorLayer
    def mock_qgs_vl(uri, name, provider):
        if uri.startswith(gpkg):
            return mem_layer
        return orig_qgs_vl(uri, name, provider)

    monkeypatch.setattr(diagnostico, "QgsVectorLayer", mock_qgs_vl)

    # Default (sem force): refresh=False, cache_id repassado
    res1 = diagnostico.carregar_fontes(["teste_zip_params"], 3106200, "Belo Horizonte", None, gpkg)
    assert "teste_zip_params" in res1["ok"]
    assert len(fetch_calls) == 1
    assert fetch_calls[0]["refresh"] is False
    assert fetch_calls[0]["cache_id"] == "anm_sigmine_lavra"

    # force=True: refresh=True, cache_id repassado
    res2 = diagnostico.carregar_fontes(["teste_zip_params"], 3106200, "Belo Horizonte", None, gpkg, force=True)
    assert "teste_zip_params" in res2["ok"]
    assert len(fetch_calls) == 2
    assert fetch_calls[1]["refresh"] is True
    assert fetch_calls[1]["cache_id"] == "anm_sigmine_lavra"



def test_carregar_fontes_raster_cog_skip_e_tree(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_raster.gpkg")
    source_raster = {
        "id": "mapbiomas_cobertura",
        "protocolo": "raster_cog",
        "endpoint": "http://example.com/cog.tif",
        "ano": 2022
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_raster])
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())
    
    muni_layer = create_nonempty_mem_layer()
    monkeypatch.setattr(diagnostico, "_municipio_poligono", lambda code: muni_layer)
    
    fetch_calls = []
    
    from qgis.core import QgsRasterLayer
    def mock_fetch_raster(url, mask_layer, output_path, layer_name, feedback=None, lang="pt"):
        fetch_calls.append(output_path)
        with open(output_path, "wb") as f:
            f.write(b"fake tif")
        class DummyRaster:
            def isValid(self):
                return True
        rl = DummyRaster()
        return rl

    monkeypatch.setattr(diagnostico.cog_raster, "fetch_layer", mock_fetch_raster)
    
    added_layers = []
    def mock_addMapLayer(layer, addToLegend=True):
        added_layers.append((layer, addToLegend))
        return True
        
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", mock_addMapLayer)
    
    class MockRoot:
        def addLayer(self, layer):
            added_layers.append((layer, "root.addLayer"))
            
    monkeypatch.setattr(QgsProject.instance(), "layerTreeRoot", lambda: MockRoot())
    
    res1 = diagnostico.carregar_fontes(["mapbiomas_cobertura"], 3106200, "Contagem", None, gpkg)
    assert "mapbiomas_cobertura" in res1["ok"]
    assert len(res1["falhou"]) == 0
    assert len(res1["pulou"]) == 0
    assert len(fetch_calls) == 1
    
    tif_path = fetch_calls[0]
    import os
    assert tif_path == str(tmp_path / "mapbiomas_cobertura_2022_3106200.tif")
    
    assert any(x[1] == "root.addLayer" for x in added_layers)
    
    res2 = diagnostico.carregar_fontes(["mapbiomas_cobertura"], 3106200, "Contagem", None, gpkg)
    assert len(res2["ok"]) == 0
    assert len(res2["pulou"]) == 1
    assert res2["pulou"][0][0] == "mapbiomas_cobertura"
    assert "ja existe" in res2["pulou"][0][1]


# --- cancelamento do osm_vias vira "pulou", nao "falhou" --------

def test_carregar_fontes_osm_vias_cancelado_vira_pulou(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test.gpkg")

    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())
    monkeypatch.setattr(
        osm_pipeline, "build_osm_municipal_network",
        lambda *args, **kwargs: {
            "raw_cache": None,
            "layers": {"osm_links_raw": None, "osm_links": None, "osm_nodes": None, "osm_problemas": None},
            "metadata": {"code_muni": "3106200", "nome_muni": "Contagem", "cancelado": True},
        })

    res = diagnostico.carregar_fontes(["osm_vias"], 3106200, "Contagem", None, gpkg)

    assert res["ok"] == []
    assert res["falhou"] == []
    assert len(res["pulou"]) == 1
    assert res["pulou"][0] == ("osm_vias", "cancelado pelo usuário")


# --- testes do _filtro_para (D5) --------------------------------

from gisbr.core.recorte import Recorte


def test_filtro_para_cql_codigo_1_codigo():
    s = {"filtro": {"tipo": "cql_codigo", "campo": "cod_municipio_ibge"}}
    cql, usa_bbox = diagnostico._filtro_para(s, "3106200", "Contagem")
    assert cql == "cod_municipio_ibge = 3106200"
    assert usa_bbox is False

    recorte = Recorte.de_municipio("3106200", "Contagem")
    cql_rec, usa_bbox_rec = diagnostico._filtro_para(s, recorte)
    assert cql_rec == "cod_municipio_ibge = 3106200"
    assert usa_bbox_rec is False


def test_filtro_para_cql_codigo_n_codigos():
    s = {"filtro": {"tipo": "cql_codigo", "campo": "cod_municipio_ibge"}}
    cql, usa_bbox = diagnostico._filtro_para(s, ["3106200", "3106705"])
    assert cql == "cod_municipio_ibge IN (3106200,3106705)"
    assert usa_bbox is False

    recorte = Recorte.de_rm("rm1", "RM Belo Horizonte", ["3106200", "3106705"])
    cql_rec, usa_bbox_rec = diagnostico._filtro_para(s, recorte)
    assert cql_rec == "cod_municipio_ibge IN (3106200,3106705)"
    assert usa_bbox_rec is False


def test_filtro_para_cql_nome_1_nome():
    s = {"filtro": {"tipo": "cql_nome", "campo": "municipio"}}
    cql, usa_bbox = diagnostico._filtro_para(s, "3106200", "Contagem")
    assert cql == "municipio = 'Contagem'"
    assert usa_bbox is False

    cql_apostrofo, _ = diagnostico._filtro_para(s, "1505536", "Pau d'Arco")
    assert cql_apostrofo == "municipio = 'Pau d''Arco'"


def test_filtro_para_cql_nome_n_nomes():
    s = {"filtro": {"tipo": "cql_nome", "campo": "municipio"}}
    cql, usa_bbox = diagnostico._filtro_para(s, ["3106200", "1505536"], ["Contagem", "Pau d'Arco"])
    assert cql == "municipio IN ('Contagem','Pau d''Arco')"
    assert usa_bbox is False

    # via de produção: o motor passa o Recorte (que carrega os nomes) — D5
    recorte = Recorte.de_rm("rm1", "RM", ["3106200", "1505536"], nomes=["Contagem", "Pau d'Arco"])
    cql_rec, usa_bbox_rec = diagnostico._filtro_para(s, recorte)
    assert cql_rec == "municipio IN ('Contagem','Pau d''Arco')"
    assert usa_bbox_rec is False


# --- testes do _filtro_para na escala UF/macro (D6) ------------


def test_filtro_para_escala_uf_macro_sigla():
    s = {
        "filtro": {
            "tipo": "cql_nome",
            "campo": "municipio",
            "uf": {"campo": "uf", "modo": "sigla"},
        }
    }
    # Escala UF: 1 UF -> uf = 'MG'
    recorte_uf = Recorte.de_agregado("uf", "MG", "Minas Gerais", ["3106200"])
    cql, usa_bbox = diagnostico._filtro_para(s, recorte_uf)
    assert cql == "uf = 'MG'"
    assert usa_bbox is False

    # Escala Macrorregião: várias UFs -> uf IN ('ES','MG','RJ','SP')
    recorte_macro = Recorte.de_agregado(
        "macro", "3", "Sudeste",
        ["3200000", "3106200", "3300000", "3500000"]
    )
    cql_macro, usa_bbox_macro = diagnostico._filtro_para(s, recorte_macro)
    assert cql_macro == "uf IN ('ES','MG','RJ','SP')"
    assert usa_bbox_macro is False


def test_filtro_para_escala_uf_macro_prefixo():
    s = {
        "filtro": {
            "tipo": "cql_codigo",
            "campo": "cd_mun",
            "uf": {"campo": "cd_mun", "modo": "prefixo"},
        }
    }
    # Escala UF: 1 UF -> cd_mun LIKE '31%'
    recorte_uf = Recorte.de_agregado("uf", "MG", "Minas Gerais", ["3106200"])
    cql, usa_bbox = diagnostico._filtro_para(s, recorte_uf)
    assert cql == "cd_mun LIKE '31%'"
    assert usa_bbox is False

    # Escala Macrorregião: várias UFs -> cd_mun LIKE '31%' OR cd_mun LIKE '32%' OR cd_mun LIKE '33%' OR cd_mun LIKE '35%'
    recorte_macro = Recorte.de_agregado(
        "macro", "3", "Sudeste",
        ["3200000", "3106200", "3300000", "3500000"]
    )
    cql_macro, usa_bbox_macro = diagnostico._filtro_para(s, recorte_macro)
    assert cql_macro == "cd_mun LIKE '31%' OR cd_mun LIKE '32%' OR cd_mun LIKE '33%' OR cd_mun LIKE '35%'"
    assert usa_bbox_macro is False


def test_filtro_para_regressao_meso():
    # Para mesorregião (e micro/RM/município), mesmo com filtro["uf"],
    # continua gerando a cláusula IN com os códigos dos municípios (byte a byte).
    s_cod = {
        "filtro": {
            "tipo": "cql_codigo",
            "campo": "cd_mun",
            "uf": {"campo": "cd_mun", "modo": "prefixo"},
        }
    }
    recorte_meso = Recorte.de_agregado(
        "meso", "3107", "Metropolitana de Belo Horizonte", ["3106200", "3118601"]
    )
    cql, usa_bbox = diagnostico._filtro_para(s_cod, recorte_meso)
    assert cql == "cd_mun IN (3106200,3118601)"
    assert usa_bbox is False

    s_nome = {
        "filtro": {
            "tipo": "cql_nome",
            "campo": "municipio",
            "uf": {"campo": "uf", "modo": "sigla"},
        }
    }
    recorte_meso_nomes = Recorte.de_agregado(
        "meso", "3107", "Metropolitana de Belo Horizonte",
        ["3106200", "3118601"], nomes=["Belo Horizonte", "Contagem"]
    )
    cql_nome, usa_bbox_nome = diagnostico._filtro_para(s_nome, recorte_meso_nomes)
    assert cql_nome == "municipio IN ('Belo Horizonte','Contagem')"
    assert usa_bbox_nome is False


def test_carrega_geobr_rm_multi_codigo(monkeypatch):
    from unittest.mock import MagicMock
    from gisbr.core.recorte import Recorte

    captured_runs = []

    def mock_run(algo, params, **kwargs):
        captured_runs.append((algo, dict(params)))
        if algo.startswith("gisbr:"):
            dummy = MagicMock()
            dummy.crs.return_value = "EPSG:4674"
            return {"OUTPUT": dummy}
        if algo == "native:mergevectorlayers":
            dummy = MagicMock()
            return {"OUTPUT": dummy}
        if algo == "native:extractbyexpression":
            layer_mock = create_nonempty_mem_layer()
            layer_mock.featureCount = lambda: 5
            return {"OUTPUT": layer_mock}
        return {}

    mock_proc = types.ModuleType("processing")
    mock_proc.run = mock_run
    monkeypatch.setitem(sys.modules, "processing", mock_proc)

    # 1 UF, 2 códigos (ex.: RMBH: Contagem 3106200, Betim 3106705)
    recorte_1uf = Recorte.de_rm("rm04501", "RMBH", ["3106200", "3106705"])
    s = {"id": "geobr_municipio", "protocolo": "geobr", "algo": "read_municipality", "recorte": "code"}

    res_layer = diagnostico._carrega_geobr(s, recorte_1uf, "geobr_municipio_rm04501")
    assert res_layer is not None
    assert res_layer.isValid()

    # Confere chamadas
    read_calls = [call for call in captured_runs if call[0] == "gisbr:read_municipality"]
    assert len(read_calls) == 1
    assert read_calls[0][1]["CODE"] == "31"

    extract_calls = [call for call in captured_runs if call[0] == "native:extractbyexpression"]
    assert len(extract_calls) == 1
    expr = extract_calls[0][1]["EXPRESSION"]
    assert "'3106200'" in expr and "'3106705'" in expr

    # 2 UFs (ex.: RIDE DF/GO: 5300108, 5200000)
    captured_runs.clear()
    recorte_2uf = Recorte.de_rm("ride1", "RIDE", ["5300108", "5200000"])
    res_layer2 = diagnostico._carrega_geobr(s, recorte_2uf, "geobr_municipio_ride1")
    assert res_layer2 is not None

    read_calls2 = [call for call in captured_runs if call[0] == "gisbr:read_municipality"]
    assert len(read_calls2) == 2
    codes_sent = {call[1]["CODE"] for call in read_calls2}
    assert codes_sent == {"53", "52"}

    merge_calls = [call for call in captured_runs if call[0] == "native:mergevectorlayers"]
    assert len(merge_calls) == 1

    extract_calls2 = [call for call in captured_runs if call[0] == "native:extractbyexpression"]
    assert len(extract_calls2) == 1
    expr2 = extract_calls2[0][1]["EXPRESSION"]
    assert "'5300108'" in expr2 and "'5200000'" in expr2


def test_carrega_geobr_favelas_sem_parquet_pula_rm(monkeypatch):
    from gisbr.core.recorte import Recorte
    from gisbr.core import capabilities

    monkeypatch.setattr(capabilities, "parquet_backend", lambda: None)
    s = {"id": "geobr_favelas", "protocolo": "geobr", "algo": "read_favela_v2", "recorte": "code", "requer_parquet": True}
    recorte = Recorte.de_rm("rm04501", "RMBH", ["3106200", "3106705"])

    layer = diagnostico._carrega_geobr(s, recorte, "geobr_favelas_rm04501")
    assert layer is not None
    assert not layer.isValid()
    assert "requer driver Parquet" in getattr(layer, "error_msg", "")


def test_carregar_fontes_raster_cog_rm_skip_e_tree(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_raster_rm.gpkg")
    source_raster = {
        "id": "mapbiomas_cobertura",
        "protocolo": "raster_cog",
        "endpoint": "http://example.com/cog.tif",
        "ano": 2023
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_raster])
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())

    rm_layer = create_nonempty_mem_layer()

    from gisbr.core.recorte import Recorte
    recorte_rm = Recorte.de_rm("04501", "RM Belo Horizonte", ["3106200", "3106705"])

    monkeypatch.setattr("gisbr.core.recorte.camada_do_recorte", lambda rec, **kwargs: rm_layer)
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))

    fetch_calls = []
    masks_used = []

    def mock_fetch_raster(url, mask_layer, output_path, layer_name, feedback=None, lang="pt"):
        fetch_calls.append(output_path)
        masks_used.append(mask_layer)
        with open(output_path, "wb") as f:
            f.write(b"fake tif")
        class DummyRaster:
            def isValid(self):
                return True
        return DummyRaster()

    monkeypatch.setattr(diagnostico.cog_raster, "fetch_layer", mock_fetch_raster)

    added_layers = []
    def mock_addMapLayer(layer, addToLegend=True):
        added_layers.append((layer, addToLegend))
        return True

    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", mock_addMapLayer)

    class MockRoot:
        def addLayer(self, layer):
            added_layers.append((layer, "root.addLayer"))

    monkeypatch.setattr(QgsProject.instance(), "layerTreeRoot", lambda: MockRoot())

    res1 = diagnostico.carregar_fontes(["mapbiomas_cobertura"], None, None, None, gpkg, recorte=recorte_rm)
    assert "mapbiomas_cobertura" in res1["ok"]
    assert len(res1["falhou"]) == 0
    assert len(res1["pulou"]) == 0
    assert len(fetch_calls) == 1

    tif_path = fetch_calls[0]
    assert tif_path == str(tmp_path / "mapbiomas_cobertura_2023_rm04501.tif")
    assert masks_used[0] == rm_layer

    res2 = diagnostico.carregar_fontes(["mapbiomas_cobertura"], None, None, None, gpkg, recorte=recorte_rm)
    assert len(res2["ok"]) == 0
    assert len(res2["pulou"]) == 1
    assert res2["pulou"][0][0] == "mapbiomas_cobertura"
    assert "ja existe" in res2["pulou"][0][1]
    assert "mapbiomas_cobertura_2023_rm04501.tif" in res2["pulou"][0][1]


def test_carregar_fontes_osm_rm_pulou(tmp_path, monkeypatch):
    from gisbr.core.recorte import Recorte
    gpkg = str(tmp_path / "test_osm_rm.gpkg")

    def fail_pipeline(*args, **kwargs):
        pytest.fail("Pipeline OSM nao deveria ser invocado em modo RM")

    monkeypatch.setattr(diagnostico.poi_pipeline, "build_osm_municipal_pois", fail_pipeline)

    recorte_rm = Recorte.de_rm("04501", "RM Belo Horizonte", ["3106200", "3106705"])

    res = diagnostico.carregar_fontes(["osm_pois"], None, None, None, gpkg, recorte=recorte_rm)

    assert len(res["falhou"]) == 0
    assert len(res["ok"]) == 0
    assert len(res["pulou"]) == 1

    pulou_dict = dict(res["pulou"])
    assert "osm_pois" in pulou_dict

    # mensagem-fonte em inglês (D5), com a tag da base no lugar (tradução PT-BR no .ts)
    assert "the pre-built OSM base for metropolitan regions (osm-20260929)" in pulou_dict["osm_pois"]
    assert "only the road network, no POIs" in pulou_dict["osm_pois"]
    assert "choose the Municipality extent to load POIs" in pulou_dict["osm_pois"]


def test_carregar_fontes_osm_vias_rm(tmp_path, monkeypatch):
    from gisbr.core.recorte import Recorte
    gpkg = str(tmp_path / "test_osm_vias_rm.gpkg")

    chocou = []
    def mock_importar_rede_rm(recorte, gpkg_path, force=False, feedback=None):
        chocou.append("importar_rede_rm")
        return {"metadata": {"pulou": "RM 04501 não está na base osm-20260929"}}

    def fail_pipeline(*args, **kwargs):
        pytest.fail("build_osm_municipal_network nao deveria ser chamado em RM")

    monkeypatch.setattr(diagnostico.osm_pipeline, "importar_rede_rm", mock_importar_rede_rm)
    monkeypatch.setattr(diagnostico.osm_pipeline, "build_osm_municipal_network", fail_pipeline)

    recorte_rm = Recorte.de_rm("04501", "RM Belo Horizonte", ["3106200", "3106705"])
    res = diagnostico.carregar_fontes(["osm_vias"], None, None, None, gpkg, recorte=recorte_rm)

    # o motivo do pulo (vindo da metadata["pulou"]) chega inteiro ao resultado
    assert len(res["pulou"]) == 1
    assert res["pulou"][0] == ("osm_vias", "RM 04501 não está na base osm-20260929")
    assert chocou == ["importar_rede_rm"]

    # em micro/meso, osm_vias continua pulando
    chocou.clear()
    recorte_micro = Recorte.de_agregado("micro", "31062", "Belo Horizonte", ["3106200"])
    res_micro = diagnostico.carregar_fontes(["osm_vias"], None, None, None, gpkg, recorte=recorte_micro)
    assert len(res_micro["pulou"]) == 1
    assert res_micro["pulou"][0][0] == "osm_vias"
    assert "escolha o recorte Município" in res_micro["pulou"][0][1]
    assert not chocou


def test_carregar_fontes_modo_rm_integracao(tmp_path, monkeypatch):
    from gisbr.core.recorte import Recorte

    gpkg = str(tmp_path / "test_rm_integ.gpkg")

    sources = [
        {
            "id": "wfs_cql",
            "protocolo": "wfs",
            "endpoint": "http://example.com/wfs",
            "type_name": "ns:camada_cql",
            "filtro": {"tipo": "cql_codigo", "campo": "code_muni"},
        },
        {
            "id": "wfs_bbox",
            "protocolo": "wfs",
            "endpoint": "http://example.com/wfs",
            "type_name": "ns:camada_bbox",
            "filtro": {"tipo": "bbox"},
        },
    ]
    monkeypatch.setattr(diagnostico, "SOURCES", sources)

    recorte_rm = Recorte.de_rm("04501", "RM Belo Horizonte", ["3106200", "3106705", "3101508"])

    rm_poly_layer = create_nonempty_mem_layer()
    monkeypatch.setattr("gisbr.core.recorte.camada_do_recorte", lambda rec, **kwargs: rm_poly_layer)

    wfs_calls = []

    def mock_fetch_layer(endpoint, type_name, layer_name, srs="EPSG:4674", cql_filter=None, bbox=None, feedback=None):
        wfs_calls.append({
            "endpoint": endpoint,
            "type_name": type_name,
            "layer_name": layer_name,
            "cql_filter": cql_filter,
            "bbox": bbox,
        })
        return create_nonempty_mem_layer()

    monkeypatch.setattr(diagnostico.wfs, "fetch_layer", mock_fetch_layer)
    monkeypatch.setattr(diagnostico, "_recorta_poligono", lambda layer, poly, name: layer)
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)

    # Primeira execução: carrega ambas as fontes
    res1 = diagnostico.carregar_fontes(["wfs_cql", "wfs_bbox"], None, None, None, gpkg, recorte=recorte_rm)

    assert res1["ok"] == ["wfs_cql", "wfs_bbox"]
    assert res1["falhou"] == []
    assert res1["pulou"] == []

    # Contrato D2:
    # 1) Duas chamadas ao conector (uma por fonte), camadas nomeadas <id>_rm<id>
    assert len(wfs_calls) == 2
    cql_call = next(c for c in wfs_calls if c["layer_name"] == "wfs_cql_rm04501")
    bbox_call = next(c for c in wfs_calls if c["layer_name"] == "wfs_bbox_rm04501")

    # 2) Filtro cql_codigo enviado com IN (...) para 3 municípios
    assert cql_call["cql_filter"] == "code_muni IN (3106200,3106705,3101508)"
    assert bbox_call["cql_filter"] is None

    # 3) GPKG gravado com uma camada por fonte (<id>_rm<id>) + limite da RM (rm_<id> / D7)
    existentes1 = diagnostico._layers_existentes(gpkg)
    assert "wfs_cql_rm04501" in existentes1
    assert "wfs_bbox_rm04501" in existentes1
    assert "rm_04501" in existentes1

    # Segunda execução sem force ("Atualizar"): pula por skip-exists
    wfs_calls.clear()
    res2 = diagnostico.carregar_fontes(["wfs_cql", "wfs_bbox"], None, None, None, gpkg, recorte=recorte_rm)

    assert res2["ok"] == []
    assert res2["falhou"] == []
    assert len(res2["pulou"]) == 2
    pulou_sids = [sid for sid, _ in res2["pulou"]]
    assert "wfs_cql" in pulou_sids
    assert "wfs_bbox" in pulou_sids
    assert len(wfs_calls) == 0


def test_carregar_fontes_modo_rm_bbox_sem_poligono_falha_sem_download(tmp_path, monkeypatch):
    from gisbr.core.recorte import Recorte

    gpkg = str(tmp_path / "test_rm_bbox_sem_poly.gpkg")

    sources = [
        {
            "id": "wfs_bbox",
            "protocolo": "wfs",
            "endpoint": "http://example.com/wfs",
            "type_name": "ns:camada_bbox",
            "filtro": {"tipo": "bbox"},
        },
    ]
    monkeypatch.setattr(diagnostico, "SOURCES", sources)

    recorte_rm = Recorte.de_rm("04501", "RM Belo Horizonte", ["3106200", "3106705", "3101508"])

    monkeypatch.setattr("gisbr.core.recorte.camada_do_recorte", lambda rec, **kwargs: None)

    busca_calls = 0

    def mock_busca_camada(*args, **kwargs):
        nonlocal busca_calls
        busca_calls += 1
        return None

    monkeypatch.setattr(diagnostico, "_busca_camada", mock_busca_camada)

    res = diagnostico.carregar_fontes(["wfs_bbox"], None, None, None, gpkg, recorte=recorte_rm)

    assert busca_calls == 0
    falhou_dict = dict(res["falhou"])
    assert "wfs_bbox" in falhou_dict
    assert recorte_rm.rotulo in falhou_dict["wfs_bbox"]








def test_d8_recorte_uf_fonte_regional_pula_sem_busca_camada(tmp_path, monkeypatch):
    from gisbr.core.recorte import Recorte
    from gisbr.core import diagnostico

    gpkg = str(tmp_path / "test_d8_regional.gpkg")
    source_regional = {
        "id": "teste_regional",
        "protocolo": "wfs",
        "escala_max": "regional"
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_regional])

    recorte_uf = Recorte.de_agregado("uf", "MG", "Minas Gerais (MG)", ["3100000"])

    busca_calls = 0
    def mock_busca_camada(*args, **kwargs):
        nonlocal busca_calls
        busca_calls += 1
        return None

    monkeypatch.setattr(diagnostico, "_busca_camada", mock_busca_camada)

    res = diagnostico.carregar_fontes(["teste_regional"], None, None, None, gpkg, recorte=recorte_uf)

    assert busca_calls == 0
    assert len(res["pulou"]) == 1
    assert res["pulou"][0][0] == "teste_regional"
    # mensagem do D8 (fonte EN; a PT-BR vem do .ts)
    assert "unavailable at the state scale" in res["pulou"][0][1]
    assert "choose a smaller area" in res["pulou"][0][1]


def test_d8_recorte_uf_cobertura_pula(tmp_path, monkeypatch):
    from gisbr.core.recorte import Recorte
    from gisbr.core import diagnostico

    gpkg = str(tmp_path / "test_d8_cobertura.gpkg")
    source_mg = {
        "id": "der_mg_rodovias",
        "protocolo": "wfs",
        "escala_max": "estado",
        "ufs": ["MG"]
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_mg])

    recorte_se = Recorte.de_agregado("uf", "SE", "Sergipe (SE)", ["2800000"])

    res = diagnostico.carregar_fontes(["der_mg_rodovias"], None, None, None, gpkg, recorte=recorte_se)

    assert len(res["pulou"]) == 1
    assert res["pulou"][0][0] == "der_mg_rodovias"
    # mensagem do D8 (fonte EN; a PT-BR vem do .ts)
    assert "state source (MG)" in res["pulou"][0][1]
    assert "not available for this area" in res["pulou"][0][1]


def test_d8_macro_fonte_estado_pula(tmp_path, monkeypatch):
    """Critério de aceite 4: na macrorregião também ficam bloqueadas as fontes
    escala_max=estado (e fontes ufs de uma UF só, pela regra do subset)."""
    from gisbr.core.recorte import Recorte
    from gisbr.core import diagnostico

    gpkg = str(tmp_path / "test_d8_macro.gpkg")
    source_estado = {
        "id": "teste_estado",
        "protocolo": "wfs",
        "escala_max": "estado"
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_estado])

    recorte_macro = Recorte.de_agregado(
        "macro", "3", "Região Sudeste", ["3106200", "3200000", "3300000", "3500000"])

    res = diagnostico.carregar_fontes(
        ["teste_estado"], None, None, None, gpkg, recorte=recorte_macro)

    assert len(res["pulou"]) == 1
    assert res["pulou"][0][0] == "teste_estado"
    assert "unavailable at the macro-region scale" in res["pulou"][0][1]


def test_d8_macro_fonte_uf_sozinha_pula_por_cobertura(tmp_path, monkeypatch):
    """Fonte ufs=["MG"] na macrorregião Sudeste: o subset (ES,MG,RJ,SP) não cabe
    em ["MG"] — bloqueada mesmo tendo MG entre as UFs do recorte."""
    from gisbr.core.recorte import Recorte
    from gisbr.core import diagnostico

    gpkg = str(tmp_path / "test_d8_macro_ufs.gpkg")
    source_mg = {
        "id": "fonte_mg",
        "protocolo": "wfs",
        "escala_max": "macrorregiao",
        "ufs": ["MG"]
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_mg])

    recorte_macro = Recorte.de_agregado(
        "macro", "3", "Região Sudeste", ["3106200", "3200000", "3300000", "3500000"])

    res = diagnostico.carregar_fontes(
        ["fonte_mg"], None, None, None, gpkg, recorte=recorte_macro)

    assert len(res["pulou"]) == 1
    assert res["pulou"][0][0] == "fonte_mg"
    assert "state source (MG)" in res["pulou"][0][1]


def test_d7_recorte_uf_dissolve_bbox(tmp_path, monkeypatch):
    from gisbr.core.recorte import Recorte
    from gisbr.core import diagnostico
    
    gpkg = str(tmp_path / "test_d7_dissolve.gpkg")
    source_bbox = {
        "id": "wfs_bbox",
        "protocolo": "wfs",
        "filtro": {"tipo": "bbox"},
        "escala_max": "macrorregiao"
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_bbox])

    recorte_uf = Recorte.de_agregado("uf", "MG", "Minas Gerais (MG)", ["3100000"])
    
    # Mock camada_do_recorte to return a valid layer
    def mock_camada_do_recorte(rec, **kwargs):
        from qgis.core import QgsVectorLayer, QgsFeature, QgsGeometry
        vl = QgsVectorLayer("Polygon?crs=epsg:4326", "poly", "memory")
        pr = vl.dataProvider()
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))"))
        pr.addFeatures([f])
        return vl
        
    monkeypatch.setattr("gisbr.core.recorte.camada_do_recorte", mock_camada_do_recorte)
    
    dissolve_calls = 0
    import sys
    from unittest.mock import MagicMock
    if "processing" not in sys.modules:
        sys.modules["processing"] = MagicMock()
    import processing
    
    def mock_processing_run(alg_name, params):
        if alg_name == "native:dissolve":
            nonlocal dissolve_calls
            dissolve_calls += 1
            # Return same as input to satisfy
            return {"OUTPUT": params["INPUT"]}
        return {"OUTPUT": None}
        
    monkeypatch.setattr(processing, "run", mock_processing_run)
    
    bbox_req_capturado = None
    
    def mock_busca_camada(s, layer_name, uf, cql, usa_bbox, bbox_req, *args, **kwargs):
        nonlocal bbox_req_capturado
        bbox_req_capturado = bbox_req
        from qgis.core import QgsVectorLayer
        return QgsVectorLayer("Point?crs=epsg:4326", "fake", "memory")
        
    monkeypatch.setattr(diagnostico, "_busca_camada", mock_busca_camada)
    monkeypatch.setattr(diagnostico, "_recorta_poligono", lambda layer, poly, name: layer)
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))
    from qgis.core import QgsProject
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)
    
    res = diagnostico.carregar_fontes(["wfs_bbox"], None, None, None, gpkg, recorte=recorte_uf)
    
    assert dissolve_calls == 1
    assert bbox_req_capturado == (0.0, 0.0, 1.0, 1.0)


def test_fora_do_recorte_macsaud():
    from gisbr.core.recorte import Recorte
    from gisbr.core.diagnostico import _fora_do_recorte
    from gisbr.core.sources import SOURCES

    recorte_macsaud = Recorte.de_agregado("macsaud", "3103", "Macrorregião de Saúde Centro (MG)", ["3106200"])

    # Fonte com escala_max="regional" liberada no recorte macsaud (escala 2)
    fonte_regional = {
        "id": "teste_regional",
        "protocolo": "wfs",
        "escala_max": "regional",
    }
    assert _fora_do_recorte(fonte_regional, recorte_macsaud) is None

    # osm_vias bloqueado no recorte macsaud
    osm_vias = next(s for s in SOURCES if s["id"] == "osm_vias")
    motivo = _fora_do_recorte(osm_vias, recorte_macsaud)
    assert motivo is not None
    assert "OpenStreetMap" in motivo

import pytest
import types
import sys

pytest.importorskip("qgis.core")

from gisbr.core import diagnostico, qgis_compat
from gisbr.core.recorte import Recorte
from qgis.core import QgsVectorLayer, QgsProject, QgsFeature, QgsGeometry, QgsField, QgsPointXY

def create_nonempty_mem_layer():
    lyr = QgsVectorLayer("Point?crs=EPSG:4674", "dummy", "memory")
    dp = lyr.dataProvider()
    f = QgsFeature()
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
    dp.addFeatures([f])
    lyr.updateExtents()
    return lyr


def test_d14_rede_integracao(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_rede.gpkg")

    sources = [
        {
            "id": "sgb_rios",
            "protocolo": "wfs",
            "endpoint": "http://example.com/wfs",
            "type_name": "ns:rios",
        },
        {
            "id": "dnit_snv",
            "protocolo": "wfs",
            "endpoint": "http://example.com/wfs",
            "type_name": "ns:snv",
            "rede": {"tipo": "rodoviaria"}
        },
        {
            "id": "der_mg_rodovias",
            "protocolo": "wfs",
            "endpoint": "http://example.com/wfs",
            "type_name": "ns:der",
            "rede": {
                "tipo": "rodoviaria",
                "duplicidade": {
                    "contra": "dnit_snv",
                    "valor_federal": "Federal",
                    "campo_jurisdicao": "jurisdicao"
                }
            }
        },
    ]
    monkeypatch.setattr(diagnostico, "SOURCES", sources)
    
    muni_layer = create_nonempty_mem_layer()
    monkeypatch.setattr("gisbr.core.recorte.camada_do_recorte", lambda rec, **kwargs: muni_layer)
    monkeypatch.setattr(diagnostico, "_municipio_poligono", lambda code: muni_layer)
    monkeypatch.setattr(diagnostico, "_recorta_poligono", lambda layer, poly, name: layer)

    def mock_fetch_layer(endpoint, type_name, layer_name, **kwargs):
        vl = QgsVectorLayer("LineString?crs=EPSG:4674", layer_name, "memory")
        dp = vl.dataProvider()
        if type_name == "ns:snv":
            dp.addAttributes([QgsField("vl_codigo", qgis_compat.field_type("string"))])
            vl.updateFields()
            f = QgsFeature(vl.fields())
            # Linha p gerar 1 no desconectado e 1 linha = gerar_problema
            f.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 1 1)"))
            f["vl_codigo"] = "040"
            
            f2 = QgsFeature(vl.fields())
            f2.setGeometry(QgsGeometry.fromWkt("LINESTRING(2 2, 3 3)"))
            f2["vl_codigo"] = "040"
            dp.addFeatures([f, f2])
            
            # Pra gerar camada de removidos, a gente coloca algo no 'montar_rede'?
            # Nao precisa. O teste dnit_snv grava as 4 camadas. Vou injetar "is_pla" True em um deles se necessario
        elif type_name == "ns:der":
            dp.addAttributes([QgsField("jurisdicao", qgis_compat.field_type("string")), QgsField("br", qgis_compat.field_type("string"))])
            vl.updateFields()
            f = QgsFeature(vl.fields())
            f.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 1 1)"))
            f["jurisdicao"] = "Federal"
            f["br"] = "040"
            dp.addFeatures([f])
        else:
            f = QgsFeature()
            f.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 1 1)"))
            dp.addFeatures([f])
        return vl

    monkeypatch.setattr(diagnostico.wfs, "fetch_layer", mock_fetch_layer)
    
    existentes = set()
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set(existentes))
    
    gravados = []
    def mock_grava_gpkg(layer, path, layer_name):
        gravados.append(layer_name)
        existentes.add(layer_name)
        return True, ""
    monkeypatch.setattr(diagnostico, "_grava_gpkg", mock_grava_gpkg)
    
    added_layers = []
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: added_layers.append(lyr.name()))
    
    orig_qgs_vl = QgsVectorLayer
    def mock_qgs_vl(uri, name, provider):
        if uri.startswith(gpkg):
            if "dnit_snv_3106200" in uri and "dnit_snv_3106200" in existentes:
                vl = orig_qgs_vl("LineString?crs=EPSG:4674", "fed", "memory")
                dp = vl.dataProvider()
                dp.addAttributes([QgsField("vl_codigo", qgis_compat.field_type("string"))])
                vl.updateFields()
                f = QgsFeature(vl.fields())
                f.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 1 1)"))
                f["vl_codigo"] = "040"
                dp.addFeatures([f])
                return vl
            # To test skip-exists
            return orig_qgs_vl("Point?crs=EPSG:4674", name, "memory")
        return orig_qgs_vl(uri, name, provider)

    monkeypatch.setattr(diagnostico, "QgsVectorLayer", mock_qgs_vl)
    
    logs = []
    class DummyFeedback:
        def isCanceled(self):
            return False
        def pushInfo(self, m):
            logs.append(m)
    fb = DummyFeedback()

    # 1) sgb_rios - saida identica a de antes
    res_rios = diagnostico.carregar_fontes(["sgb_rios"], 3106200, "Contagem", None, gpkg, feedback=fb)
    assert "sgb_rios" in res_rios["ok"]
    assert "sgb_rios_3106200" in gravados

    # 2) der_mg_rodovias SEM dnit -> loga aviso e grava tudo
    gravados.clear()
    logs.clear()
    res_der_sem = diagnostico.carregar_fontes(["der_mg_rodovias"], 3106200, "Contagem", None, gpkg, feedback=fb)
    assert "der_mg_rodovias" in res_der_sem["ok"]
    assert any("camada federal dnit_snv_3106200 não encontrada" in msg for msg in logs)
    assert "der_mg_rodovias_3106200" in gravados # links
    assert "der_mg_rodovias_nos_3106200" in gravados # nos

    # 3) dnit_snv grava as camadas
    gravados.clear()
    logs.clear()
    res_dnit = diagnostico.carregar_fontes(["dnit_snv"], 3106200, "Contagem", None, gpkg, feedback=fb)
    assert "dnit_snv" in res_dnit["ok"]
    assert "dnit_snv_3106200" in gravados
    assert "dnit_snv_nos_3106200" in gravados

    # 4) der_mg_rodovias COM dnit (ja existe no gpkg agora) -> perde trecho federal
    gravados.clear()
    logs.clear()
    # we need to remove der_mg_rodovias_3106200 from existentes so it doesn't skip
    existentes.remove("der_mg_rodovias_3106200")
    existentes.add("dnit_snv_3106200") # to be sure
    res_der_com = diagnostico.carregar_fontes(["der_mg_rodovias"], 3106200, "Contagem", None, gpkg, feedback=fb)
    assert len(res_der_com["pulou"]) == 1
    assert res_der_com["pulou"][0][0] == "der_mg_rodovias"
    assert "todos os trechos eram planejados/inexistentes" in res_der_com["pulou"][0][1]

    # 5) skip-exists continua pela camada links
    gravados.clear()
    existentes.add("der_mg_rodovias_3106200")
    res_skip = diagnostico.carregar_fontes(["der_mg_rodovias"], 3106200, "Contagem", None, gpkg, feedback=fb)
    assert len(res_skip["pulou"]) == 1
    assert res_skip["pulou"][0][0] == "der_mg_rodovias"
    assert "ja existe" in res_skip["pulou"][0][1]


def test_cql_vigencia_com_bbox():
    s = {
        "id": "dnit_snv",
        "srs": "EPSG:4674",
        "geom_campo": "geom",
        "vigencia": {"inicio": "dt_ini", "fim": "dt_fim", "campo_versao": "Versao_SNV"},
    }
    hoje = date(2026, 11, 23)
    bbox = (-44.2, -20.1, -43.9, -19.8)
    res = diagnostico._cql_vigencia(s, bbox=bbox, hoje=hoje)
    assert res == "dt_ini <= '2026-11-23' AND dt_fim >= '2026-11-23' AND BBOX(geom,-44.2,-20.1,-43.9,-19.8,'EPSG:4674')"


def test_cql_vigencia_sem_bbox():
    s = {
        "id": "dnit_snv",
        "vigencia": {"inicio": "dt_ini", "fim": "dt_fim"},
    }
    hoje = date(2026, 11, 23)
    res = diagnostico._cql_vigencia(s, bbox=None, hoje=hoje)
    assert res == "dt_ini <= '2026-11-23' AND dt_fim >= '2026-11-23'"


def test_cql_vigencia_sem_vigencia():
    s = {"id": "qualquer_fonte"}
    assert diagnostico._cql_vigencia(s) is None
    assert diagnostico._cql_vigencia(s, bbox=(-44.2, -20.1, -43.9, -19.8)) is None


def test_busca_camada_wfs_vigencia_e_bbox(monkeypatch):
    captured = {}
    def mock_fetch(endpoint, type_name, layer_name, **kwargs):
        captured["endpoint"] = endpoint
        captured["type_name"] = type_name
        captured["layer_name"] = layer_name
        captured.update(kwargs)
        return create_nonempty_mem_layer()

    monkeypatch.setattr(diagnostico.wfs, "fetch_layer", mock_fetch)

    s = {
        "id": "dnit_snv",
        "protocolo": "wfs",
        "endpoint": "https://servicos.dnit.gov.br/dnitgeo/geoserver/wfs",
        "type_name": "vgeo:vw_snv_rod",
        "srs": "EPSG:4674",
        "geom_campo": "geom",
        "vigencia": {"inicio": "dt_ini", "fim": "dt_fim", "campo_versao": "Versao_SNV"},
    }
    bbox = (-44.2, -20.1, -43.9, -19.8)
    lyr = diagnostico._busca_camada(s, "dnit_snv_test", "mg", cql=None, usa_bbox=True,
                                    bbox=bbox, code_muni="3106200", gpkg_path="/tmp/test.gpkg")

    assert lyr is not None
    assert captured["bbox"] is None
    cql = captured["cql_filter"]
    assert "dt_ini <=" in cql
    assert "dt_fim >=" in cql
    assert "BBOX(geom,-44.2,-20.1,-43.9,-19.8,'EPSG:4674')" in cql

    # Se a fonte ja tiver CQL proprio, deve juntar com AND
    captured.clear()
    diagnostico._busca_camada(s, "dnit_snv_test", "mg", cql="uf = 'MG'", usa_bbox=True,
                              bbox=bbox, code_muni="3106200", gpkg_path="/tmp/test.gpkg")
    assert captured["bbox"] is None
    assert captured["cql_filter"].startswith("(uf = 'MG') AND (dt_ini <=")


def test_busca_camada_vigencia_logging(monkeypatch):
    from qgis.core import QgsField
    from gisbr.core import qgis_compat

    def mock_fetch(endpoint, type_name, layer_name, **kwargs):
        lyr = QgsVectorLayer("LineString?crs=EPSG:4674", layer_name, "memory")
        dp = lyr.dataProvider()
        dp.addAttributes([QgsField("Versao_SNV", qgis_compat.field_type("string"))])
        lyr.updateFields()
        f1 = QgsFeature(lyr.fields())
        f1.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 1 1)"))
        f1["Versao_SNV"] = "202610A"
        dp.addFeatures([f1])
        return lyr

    monkeypatch.setattr(diagnostico.wfs, "fetch_layer", mock_fetch)

    logs = []
    class DummyFeedback:
        def pushInfo(self, m):
            logs.append(m)

    fb = DummyFeedback()
    s = {
        "id": "dnit_snv",
        "nome": "DNIT — SNV",
        "protocolo": "wfs",
        "endpoint": "https://servicos.dnit.gov.br/dnitgeo/geoserver/wfs",
        "type_name": "vgeo:vw_snv_rod",
        "vigencia": {"inicio": "dt_ini", "fim": "dt_fim", "campo_versao": "Versao_SNV"},
    }
    diagnostico._busca_camada(s, "dnit_snv_test", "mg", cql=None, usa_bbox=True,
                              bbox=(-44.2, -20.1, -43.9, -19.8), code_muni="3106200",
                              gpkg_path="/tmp/test.gpkg", feedback=fb)

    assert any("DNIT — SNV: edição 202610A" in m for m in logs)
    assert not any("mais de uma edição" in m for m in logs)

    # Multi-editions warning
    def mock_fetch_multi(endpoint, type_name, layer_name, **kwargs):
        lyr = QgsVectorLayer("LineString?crs=EPSG:4674", layer_name, "memory")
        dp = lyr.dataProvider()
        dp.addAttributes([QgsField("Versao_SNV", qgis_compat.field_type("string"))])
        lyr.updateFields()
        f1 = QgsFeature(lyr.fields())
        f1.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 1 1)"))
        f1["Versao_SNV"] = "202607A"
        f2 = QgsFeature(lyr.fields())
        f2.setGeometry(QgsGeometry.fromWkt("LINESTRING(1 1, 2 2)"))
        f2["Versao_SNV"] = "202610A"
        dp.addFeatures([f1, f2])
        return lyr

    monkeypatch.setattr(diagnostico.wfs, "fetch_layer", mock_fetch_multi)
    logs.clear()
    diagnostico._busca_camada(s, "dnit_snv_test", "mg", cql=None, usa_bbox=True,
                              bbox=(-44.2, -20.1, -43.9, -19.8), code_muni="3106200",
                              gpkg_path="/tmp/test.gpkg", feedback=fb)

    assert any("DNIT — SNV: edição 202607A, 202610A" in m for m in logs)
    assert any("mais de uma edição encontrada" in m for m in logs)


# --- testes do motor na escala Brasil / pais (D2, D5) -----------


def test_filtro_para_pais_cql_codigo_com_uf():
    s = {
        "filtro": {
            "tipo": "cql_codigo",
            "campo": "cd_mun",
            "uf": {"campo": "cd_mun", "modo": "prefixo"},
        }
    }
    recorte_pais = Recorte.de_pais()
    assert diagnostico._filtro_para(s, recorte_pais) == (None, False)


def test_carregar_fontes_pais_wfs_bbox_sem_bbox_e_sem_clip(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_pais_wfs.gpkg")
    source_wfs = {
        "id": "wfs_nacional",
        "protocolo": "wfs",
        "endpoint": "http://example.com/wfs",
        "type_name": "ns:nacional",
        "filtro": {"tipo": "bbox"},
        "escala_max": "pais",
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_wfs])
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())

    mem_layer = create_nonempty_mem_layer()
    busca_calls = []

    def mock_busca_camada(s, layer_name, uf, cql, usa_bbox, bbox_req, *args, **kwargs):
        busca_calls.append({"cql": cql, "usa_bbox": usa_bbox, "bbox_req": bbox_req})
        return mem_layer

    recorta_calls = []

    def mock_recorta_poligono(*args, **kwargs):
        recorta_calls.append((args, kwargs))
        pytest.fail("_recorta_poligono nao deveria ser chamado no recorte pais")

    monkeypatch.setattr(diagnostico, "_busca_camada", mock_busca_camada)
    monkeypatch.setattr(diagnostico, "_recorta_poligono", mock_recorta_poligono)
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)

    orig_qgs_vl = QgsVectorLayer

    def mock_qgs_vl(uri, name, provider):
        if uri.startswith(gpkg):
            return mem_layer
        return orig_qgs_vl(uri, name, provider)

    monkeypatch.setattr(diagnostico, "QgsVectorLayer", mock_qgs_vl)

    res = diagnostico.carregar_fontes(
        ["wfs_nacional"], None, None, None, gpkg, recorte=Recorte.de_pais()
    )

    assert res["ok"] == ["wfs_nacional"]
    assert res["falhou"] == []
    assert res["pulou"] == []
    assert len(busca_calls) == 1
    assert busca_calls[0]["usa_bbox"] is False
    assert busca_calls[0]["cql"] is None
    assert len(recorta_calls) == 0


def test_carregar_fontes_pais_dnit_snv_mantem_cql_vigencia(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_pais_dnit.gpkg")
    source_dnit = {
        "id": "dnit_snv",
        "nome": "DNIT — SNV (rodovias federais)",
        "protocolo": "wfs",
        "endpoint": "https://servicos.dnit.gov.br/dnitgeo/geoserver/wfs",
        "type_name": "vgeo:vw_snv_rod",
        "srs": "EPSG:4674",
        "geom_campo": "geom",
        "filtro": {"tipo": "bbox"},
        "escala_max": "pais",
        "vigencia": {"inicio": "dt_ini", "fim": "dt_fim", "campo_versao": "Versao_SNV"},
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_dnit])
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())

    mem_layer = create_nonempty_mem_layer()
    wfs_calls = []

    def mock_fetch_layer(endpoint, type_name, layer_name, **kwargs):
        wfs_calls.append({"endpoint": endpoint, "type_name": type_name, "layer_name": layer_name, **kwargs})
        return mem_layer

    monkeypatch.setattr(diagnostico.wfs, "fetch_layer", mock_fetch_layer)
    monkeypatch.setattr(
        diagnostico, "_recorta_poligono",
        lambda *args, **kwargs: pytest.fail("_recorta_poligono nao deveria ser chamado no recorte pais")
    )
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)

    orig_qgs_vl = QgsVectorLayer

    def mock_qgs_vl(uri, name, provider):
        if uri.startswith(gpkg):
            return mem_layer
        return orig_qgs_vl(uri, name, provider)

    monkeypatch.setattr(diagnostico, "QgsVectorLayer", mock_qgs_vl)

    res = diagnostico.carregar_fontes(
        ["dnit_snv"], None, None, None, gpkg, recorte=Recorte.de_pais()
    )

    assert res["ok"] == ["dnit_snv"]
    assert res["falhou"] == []
    assert len(wfs_calls) == 1
    assert wfs_calls[0]["bbox"] is None
    cql = wfs_calls[0]["cql_filter"]
    assert cql is not None
    assert "dt_ini <=" in cql
    assert "dt_fim >=" in cql
    assert "BBOX(" not in cql


def test_carregar_fontes_pais_geobr_bbox_sem_clip_e_code_all(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_pais_geobr.gpkg")
    source_geobr = {
        "id": "geobr_biomas",
        "protocolo": "geobr",
        "algo": "read_biomes",
        "recorte": "bbox",
        "escala_max": "pais",
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_geobr])
    monkeypatch.setattr(diagnostico, "_layers_existentes", lambda path: set())

    captured_runs = []

    def mock_run(algo, params):
        captured_runs.append((algo, dict(params)))
        return {"OUTPUT": "mem_layer"}

    mock_proc = types.ModuleType("processing")
    mock_proc.run = mock_run
    monkeypatch.setitem(sys.modules, "processing", mock_proc)

    mem_layer = create_nonempty_mem_layer()
    monkeypatch.setattr(diagnostico, "_resolve_out", lambda out, name: mem_layer)
    monkeypatch.setattr(
        diagnostico, "_recorta_poligono",
        lambda *args, **kwargs: pytest.fail("_recorta_poligono nao deveria ser chamado no recorte pais")
    )
    monkeypatch.setattr(diagnostico, "_grava_gpkg", lambda layer, path, name: (True, ""))
    monkeypatch.setattr(QgsProject.instance(), "addMapLayer", lambda lyr: None)

    orig_qgs_vl = QgsVectorLayer

    def mock_qgs_vl(uri, name, provider):
        if uri.startswith(gpkg):
            return mem_layer
        return orig_qgs_vl(uri, name, provider)

    monkeypatch.setattr(diagnostico, "QgsVectorLayer", mock_qgs_vl)

    recorte_pais = Recorte.de_pais()
    assert diagnostico._usou_bbox(source_geobr, True, recorte_pais) is False

    res = diagnostico.carregar_fontes(
        ["geobr_biomas"], None, None, None, gpkg, recorte=recorte_pais
    )

    assert res["ok"] == ["geobr_biomas"]
    assert res["falhou"] == []
    assert len(captured_runs) == 1
    assert captured_runs[0][0] == "gisbr:read_biomes"
    assert captured_runs[0][1]["CODE"] == "all"


def test_carregar_fontes_pais_fonte_estado_pula_por_escala(tmp_path, monkeypatch):
    gpkg = str(tmp_path / "test_pais_escala.gpkg")
    source_estado = {
        "id": "teste_estado",
        "protocolo": "wfs",
        "escala_max": "estado",
    }
    monkeypatch.setattr(diagnostico, "SOURCES", [source_estado])

    busca_calls = []
    monkeypatch.setattr(diagnostico, "_busca_camada", lambda *args, **kwargs: busca_calls.append(1))

    res = diagnostico.carregar_fontes(
        ["teste_estado"], None, None, None, gpkg, recorte=Recorte.de_pais()
    )

    assert len(busca_calls) == 0
    assert res["ok"] == []
    assert res["falhou"] == []
    assert len(res["pulou"]) == 1
    assert res["pulou"][0][0] == "teste_estado"
    assert "unavailable at the national scale" in res["pulou"][0][1]
    assert "choose a smaller area" in res["pulou"][0][1]



