# -*- coding: utf-8 -*-
"""Testes headless do painel DiagnosticoDock (D8)."""

import pytest

pytest.importorskip("qgis.core")

from qgis.PyQt.QtCore import Qt
from gisbr.gui import diagnostico_dock
from gisbr.gui.diagnostico_dock import DiagnosticoDock, TAB_CENSO, TAB_LOG, _LogFeedback
from gisbr.core import catalog_censo

_SETTINGS_STORE = {}


class MemoryQSettings:
    def value(self, key, default=None):
        return _SETTINGS_STORE.get(key, default)

    def setValue(self, key, value):
        _SETTINGS_STORE[key] = value


@pytest.fixture
def dock(qgis_app, monkeypatch):
    if qgis_app is None:
        pytest.skip("qgis app não disponível")

    _SETTINGS_STORE.clear()

    monkeypatch.setattr(catalog_censo, "available_years", lambda: [2000, 2010, 2022])
    monkeypatch.setattr(
        catalog_censo,
        "available_datasets_por_ano",
        lambda: {2000: ["Basico"], 2010: ["Basico", "DomicilioRenda"], 2022: ["Basico"]},
    )
    monkeypatch.setattr(
        diagnostico_dock, "QSettings", lambda *args, **kwargs: MemoryQSettings()
    )

    return DiagnosticoDock(iface=None)


def _find_tree_item_by_user_data(tree, target_id):
    for i in range(tree.topLevelItemCount()):
        parent = tree.topLevelItem(i)
        for j in range(parent.childCount()):
            child = parent.child(j)
            if child.data(0, Qt.ItemDataRole.UserRole) == target_id:
                return child
    return None


def test_dock_tab_count_and_labels(dock):
    assert dock.tabs.count() == 5
    labels = [dock.tabs.tabText(i) for i in range(dock.tabs.count())]
    assert labels == ["Location", "Sources", "Census", "Output", "Log"]


def test_aba_censo_inicialmente_desabilitada(dock):
    assert dock.tabs.isTabEnabled(TAB_CENSO) is False
    assert dock.tabs.tabToolTip(TAB_CENSO) != ""


def test_marcar_desmarcar_geobr_setores_habilita_aba_censo(dock):
    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    assert item is not None

    item.setCheckState(0, Qt.CheckState.Checked)
    assert dock.tabs.isTabEnabled(TAB_CENSO) is True
    assert dock.tabs.tabToolTip(TAB_CENSO) == ""

    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert dock.tabs.isTabEnabled(TAB_CENSO) is False
    assert dock.tabs.tabToolTip(TAB_CENSO) != ""


def test_selected_source_ids(dock):
    for i in range(dock.tree.topLevelItemCount()):
        parent = dock.tree.topLevelItem(i)
        for j in range(parent.childCount()):
            parent.child(j).setCheckState(0, Qt.CheckState.Unchecked)

    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    assert item is not None
    item.setCheckState(0, Qt.CheckState.Checked)

    assert dock._selected_source_ids() == ["geobr_setores"]


def test_log_focar(dock):
    dock._log("oi", focar=True)
    assert "oi" in dock.txt_log.toPlainText()
    assert dock.tabs.currentIndex() == TAB_LOG


def test_mapbiomas_ano_combobox_habilita_deshabilita(dock):
    assert dock.cmb_mapbiomas_ano.isEnabled() is False

    item = _find_tree_item_by_user_data(dock.tree, "mapbiomas_cobertura")
    assert item is not None

    item.setCheckState(0, Qt.CheckState.Checked)
    assert dock.cmb_mapbiomas_ano.isEnabled() is True

    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert dock.cmb_mapbiomas_ano.isEnabled() is False


def test_mapbiomas_ano_qsettings_persistencia(dock, monkeypatch):
    _SETTINGS_STORE["gisbr/mapbiomas_ano"] = 2015
    new_dock = DiagnosticoDock(iface=None)
    assert new_dock.cmb_mapbiomas_ano.currentData() == 2015

    idx_2020 = new_dock.cmb_mapbiomas_ano.findData(2020)
    assert idx_2020 != -1
    new_dock.cmb_mapbiomas_ano.setCurrentIndex(idx_2020)

    assert _SETTINGS_STORE.get("gisbr/mapbiomas_ano") == 2020


# --- barra de progresso -------------------------------------

def test_progress_bar_e_botao_cancelar_comecam_escondidos(dock):
    assert dock.progress_bar.isVisible() is False
    assert dock.btn_cancelar.isVisible() is False


def test_logfeedback_sem_barra_continua_funcionando_como_antes(dock):
    # Sem `progress_bar` (default None), _LogFeedback nao pode quebrar —
    # so loga e reporta progresso pela API padrao do QgsProcessingFeedback.
    fb = _LogFeedback(dock.txt_log)
    fb.pushInfo("mensagem de teste")
    fb.setProgressText("etapa")
    fb.setProgress(42)
    assert "mensagem de teste" in dock.txt_log.toPlainText()
    assert fb.progress() == 42


def test_logfeedback_com_barra_atualiza_valor_e_formato(dock):
    fb = _LogFeedback(dock.txt_log, progress_bar=dock.progress_bar)
    fb.setProgressText("Consultando Overpass")
    fb.setProgress(55)
    assert dock.progress_bar.value() == 55
    assert "Consultando Overpass" in dock.progress_bar.format()


def test_on_cancelar_chama_cancel_do_feedback_atual(dock):
    fb = _LogFeedback(dock.txt_log, progress_bar=dock.progress_bar)
    dock._feedback_atual = fb
    dock.btn_cancelar.setEnabled(True)

    dock._on_cancelar()

    assert fb.isCanceled() is True
    assert dock.btn_cancelar.isEnabled() is False


def test_on_cancelar_sem_feedback_atual_nao_quebra(dock):
    dock._feedback_atual = None
    dock._on_cancelar()  # nao deve lancar excecao


# --- OsmNetworkTask no painel (roda em segundo plano, sem travar a UI) ---

class _TaskDuplo:
    """Duplo mínimo de OsmNetworkTask para testar `_on_cancelar`."""

    def __init__(self):
        self.cancelado = False

    def cancel(self):
        self.cancelado = True

    def isCanceled(self):
        return self.cancelado


def test_on_cancelar_chama_cancel_da_task_osm(dock):
    task = _TaskDuplo()
    dock._task_osm = task
    dock.btn_cancelar.setEnabled(True)

    dock._on_cancelar()

    assert task.cancelado is True
    assert dock.btn_cancelar.isEnabled() is False


def test_iniciar_osm_vias_nao_sobrescreve_task_em_andamento(dock):
    """Guarda contra clique duplo em 'Load selected': o botão volta a ficar
    habilitado antes da task de OSM terminar (finally do trecho síncrono) —
    sem a guarda, uma segunda chamada sobrescreveria `_task_osm`, deixando a
    primeira órfã e as duas gravando no mesmo GeoPackage."""
    task_existente = _TaskDuplo()
    dock._task_osm = task_existente

    dock._iniciar_osm_vias("3106200", "Belo Horizonte", "/tmp/x.gpkg", force=False)

    assert dock._task_osm is task_existente
    assert "SKIPPED osm_vias" in dock.txt_log.toPlainText()
    assert "already in progress" in dock.txt_log.toPlainText()


def test_on_osm_concluida_none_por_cancelamento_nao_quebra_e_loga(dock):
    task = _TaskDuplo()
    task.cancelado = True
    dock._task_osm = task
    dock._osm_code, dock._osm_nome, dock._osm_gpkg = "3106200", "Belo Horizonte", "/tmp/x.gpkg"
    dock.progress_bar.setVisible(True)
    dock.btn_cancelar.setVisible(True)

    dock._on_osm_concluida(None)

    assert "SKIPPED osm_vias" in dock.txt_log.toPlainText()
    assert dock.progress_bar.isVisible() is False
    assert dock.btn_cancelar.isVisible() is False
    assert dock._task_osm is None


def test_on_osm_concluida_none_por_erro_nao_quebra_e_loga(dock):
    class _TaskComErro:
        erro = "Erro no Overpass: timeout"
        sem_vias = False
        def isCanceled(self):
            return False

    dock._task_osm = _TaskComErro()
    dock._osm_code, dock._osm_nome, dock._osm_gpkg = "3106200", "Belo Horizonte", "/tmp/x.gpkg"

    dock._on_osm_concluida(None)

    assert "FAILED osm_vias" in dock.txt_log.toPlainText()
    assert "timeout" in dock.txt_log.toPlainText()


def test_on_osm_concluida_none_por_sem_vias_loga_skipped_nao_failed(dock):
    """Paridade com o caminho síncrono: 'nenhuma via no bbox' é SKIPPED, não
    FAILED, não importa se veio do `OsmNetworkTask` ou de `carregar_fontes`."""
    class _TaskSemVias:
        erro = "nenhum way com highway encontrado no bbox"
        sem_vias = True
        def isCanceled(self):
            return False

    dock._task_osm = _TaskSemVias()
    dock._osm_code, dock._osm_nome, dock._osm_gpkg = "3106200", "Belo Horizonte", "/tmp/x.gpkg"

    dock._on_osm_concluida(None)

    texto = dock.txt_log.toPlainText()
    assert "SKIPPED osm_vias" in texto
    assert "nenhum way com highway encontrado no bbox" in texto
    assert "FAILED" not in texto


def test_on_osm_concluida_com_dados_sintéticos_adiciona_camadas(dock, tmp_path):
    from qgis.core import QgsProject
    from gisbr.core import osm_pipeline

    dock._task_osm = None
    code, nome = "3106200", "Belo Horizonte"
    gpkg = str(tmp_path / "test.gpkg")
    dock._osm_code, dock._osm_nome, dock._osm_gpkg = code, nome, gpkg

    payload = {
        "elements": [
            {"type": "node", "id": 1, "lat": -19.95, "lon": -43.95},
            {"type": "node", "id": 2, "lat": -19.95, "lon": -43.94},
            {"type": "way", "id": 100, "nodes": [1, 2], "tags": {"highway": "residential"}},
        ]
    }

    from qgis.core import QgsFeature, QgsGeometry, QgsVectorLayer
    municipio = QgsVectorLayer("Polygon?crs=EPSG:4674", "municipio", "memory")
    municipio.startEditing()
    feat = QgsFeature(municipio.fields())
    feat.setGeometry(QgsGeometry.fromWkt("POLYGON((-44 -20, -43.9 -20, -43.9 -19.9, -44 -19.9, -44 -20))"))
    municipio.addFeature(feat)
    municipio.commitChanges()
    bbox = osm_pipeline._bbox_da_camada(municipio)
    mun_geom = osm_pipeline._geometria_municipio(municipio)

    import gisbr.core.osm_pipeline as osm_pipeline_mod
    orig_fetch = osm_pipeline_mod.osm.fetch_overpass_json
    orig_save = osm_pipeline_mod.osm.save_overpass_cache
    orig_load = osm_pipeline_mod.osm.load_overpass_cache
    osm_pipeline_mod.osm.fetch_overpass_json = lambda *a, **k: payload
    osm_pipeline_mod.osm.save_overpass_cache = lambda *a, **k: None
    osm_pipeline_mod.osm.load_overpass_cache = lambda *a, **k: None
    try:
        dados = osm_pipeline.compute_osm_network(code, nome, bbox, mun_geom, cache_dir=tmp_path)
    finally:
        osm_pipeline_mod.osm.fetch_overpass_json = orig_fetch
        osm_pipeline_mod.osm.save_overpass_cache = orig_save
        osm_pipeline_mod.osm.load_overpass_cache = orig_load

    antes = set(QgsProject.instance().mapLayers().keys())
    try:
        dock._on_osm_concluida(dados)

        assert "OK: osm_links (GPKG)" in dock.txt_log.toPlainText()
        assert "OK: osm_nodes (GPKG)" in dock.txt_log.toPlainText()

        depois = QgsProject.instance().mapLayers()
        novas = [lyr for lid, lyr in depois.items() if lid not in antes]
        nomes = {lyr.name() for lyr in novas}
        assert any(n.startswith("osm_links") for n in nomes)
        assert any(n.startswith("osm_nodes") for n in nomes)
    finally:
        depois_ids = set(QgsProject.instance().mapLayers().keys())
        QgsProject.instance().removeMapLayers(list(depois_ids - antes))


# --- testes da selecao de modo de recorte (Municipio x RM) ---

def test_modo_recorte_inicial_e_municipio(dock):
    from gisbr.gui.diagnostico_dock import ModoRecorte
    assert dock.modo_recorte == ModoRecorte.MUNICIPIO
    assert dock.rad_muni.isChecked() is True
    assert dock.rad_rm.isChecked() is False

    # Widgets do modo municipio habilitados
    assert dock.cmb_muni.isEnabled() is True
    assert dock.ed_muni.isEnabled() is True
    assert dock.lbl_muni.isEnabled() is True
    assert dock.lbl_ed_muni.isEnabled() is True

    # Widgets do modo RM desabilitados
    assert dock.cmb_rm.isEnabled() is False
    assert dock.lst_rm_munis.isEnabled() is False
    assert dock.lbl_rm.isEnabled() is False
    assert dock.lbl_rm_munis_count.isEnabled() is False


def test_troca_modo_habilita_deshabilita_widgets_e_limpa_estado(dock):
    from gisbr.gui.diagnostico_dock import ModoRecorte

    # Alterna para modo RM
    dock.rad_rm.setChecked(True)

    assert dock.modo_recorte == ModoRecorte.RM
    assert dock.rad_rm.isChecked() is True
    assert dock.rad_muni.isChecked() is False

    # Widgets do modo municipio desabilitados
    assert dock.cmb_muni.isEnabled() is False
    assert dock.ed_muni.isEnabled() is False
    assert dock.lbl_muni.isEnabled() is False
    assert dock.lbl_ed_muni.isEnabled() is False

    # Widgets do modo RM habilitados
    assert dock.cmb_rm.isEnabled() is True
    assert dock.lst_rm_munis.isEnabled() is True
    assert dock.lbl_rm.isEnabled() is True
    assert dock.lbl_rm_munis_count.isEnabled() is True

    # Alterna de volta para modo municipio
    dock.rad_muni.setChecked(True)
    assert dock.modo_recorte == ModoRecorte.MUNICIPIO
    assert dock.cmb_muni.isEnabled() is True
    assert dock.cmb_rm.isEnabled() is False


def test_modo_rm_selecao_uf_mg_e_rm_bh(dock, monkeypatch):
    # Garantir que _listar_municipios NAO e chamado em modo RM
    listar_muni_chamado = False
    def _fake_listar_muni(uf):
        nonlocal listar_muni_chamado
        listar_muni_chamado = True
        return {}

    monkeypatch.setattr(dock, "_listar_municipios", _fake_listar_muni)

    # Marca modo RM
    dock.rad_rm.setChecked(True)

    # Escolhe UF MG
    idx_mg = dock.cmb_uf.findData("MG")
    assert idx_mg != -1
    dock.cmb_uf.setCurrentIndex(idx_mg)

    # _listar_municipios nao deve ter sido chamado (sem download de malha)
    assert listar_muni_chamado is False

    # cmb_rm deve conter 4 RMs
    assert dock.cmb_rm.count() == 4

    # Escolher RM de BH (id "03101" ou texto contendo "Belo Horizonte")
    idx_bh = -1
    for i in range(dock.cmb_rm.count()):
        text = dock.cmb_rm.itemText(i)
        if "Belo Horizonte" in text and "Colar" not in text:
            idx_bh = i
            break

    assert idx_bh != -1
    dock.cmb_rm.setCurrentIndex(idx_bh)

    # Lista de municipios membros deve conter 34 itens
    assert dock.lst_rm_munis.count() == 34
    assert "34" in dock.lbl_rm_munis_count.text()


def test_modo_rm_desabilita_osm_pois_e_loga_motivo(dock):
    vias_item = _find_tree_item_by_user_data(dock.tree, "osm_vias")
    pois_item = _find_tree_item_by_user_data(dock.tree, "osm_pois")
    assert vias_item is not None
    assert pois_item is not None
    vias_item.setCheckState(0, Qt.CheckState.Checked)
    pois_item.setCheckState(0, Qt.CheckState.Checked)

    # Entra no modo RM
    dock.rad_rm.setChecked(True)

    # Verifica se osm_pois foi desmarcado e desabilitado
    assert pois_item.checkState(0) == Qt.CheckState.Unchecked
    assert bool(pois_item.flags() & Qt.ItemFlag.ItemIsEnabled) is False

    # Verifica se osm_vias continua marcado e habilitado
    assert vias_item.checkState(0) == Qt.CheckState.Checked
    assert bool(vias_item.flags() & Qt.ItemFlag.ItemIsEnabled) is True

    # Verifica se a razão foi logada no log
    log_text = dock.txt_log.toPlainText()
    assert "pois" in log_text.lower() or "municipality" in log_text.lower()

    # Volta para modo município
    dock.rad_muni.setChecked(True)
    assert bool(pois_item.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(vias_item.flags() & Qt.ItemFlag.ItemIsEnabled) is True


def test_modo_rm_on_carregar_sem_rm_escolhida_valida_mensagem(dock, monkeypatch):
    carregar_chamado = False
    def _fake_carregar_fontes(*args, **kwargs):
        nonlocal carregar_chamado
        carregar_chamado = True
        return {"ok": [], "falhou": [], "pulou": []}

    monkeypatch.setattr(diagnostico_dock.diagnostico, "carregar_fontes", _fake_carregar_fontes)

    dock.rad_rm.setChecked(True)
    dock.ed_gpkg.setText("/tmp/test.gpkg")

    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    item.setCheckState(0, Qt.CheckState.Checked)

    # Não seleciona NENHUMA RM
    dock._on_carregar()

    assert carregar_chamado is False
    assert "Select a metropolitan region" in dock.txt_log.toPlainText()


def test_modo_rm_on_carregar_chama_carregar_fontes_com_recorte_rm_e_sem_task_osm(dock, monkeypatch):
    captured_kwargs = {}
    def _fake_carregar_fontes(*args, **kwargs):
        captured_kwargs.update(kwargs)
        captured_kwargs["source_ids"] = args[0]
        return {"ok": ["geobr_setores"], "falhou": [], "pulou": []}

    osm_iniciado = False
    def _fake_iniciar_osm_vias(*args, **kwargs):
        nonlocal osm_iniciado
        osm_iniciado = True

    monkeypatch.setattr(diagnostico_dock.diagnostico, "carregar_fontes", _fake_carregar_fontes)
    monkeypatch.setattr(dock, "_iniciar_osm_vias", _fake_iniciar_osm_vias)

    dock.rad_rm.setChecked(True)
    idx_mg = dock.cmb_uf.findData("MG")
    dock.cmb_uf.setCurrentIndex(idx_mg)

    idx_bh = -1
    for i in range(dock.cmb_rm.count()):
        if dock.cmb_rm.itemData(i) == "04501":
            idx_bh = i
            break
    assert idx_bh != -1
    dock.cmb_rm.setCurrentIndex(idx_bh)

    dock.ed_gpkg.setText("/tmp/rm_test.gpkg")

    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    item.setCheckState(0, Qt.CheckState.Checked)
    # osm_vias fica habilitado no modo RM (base pré-processada, D5) e tem de
    # seguir pelo fluxo síncrono de carregar_fontes — nunca pela OsmNetworkTask
    vias_item = _find_tree_item_by_user_data(dock.tree, "osm_vias")
    vias_item.setCheckState(0, Qt.CheckState.Checked)

    dock._on_carregar()

    assert osm_iniciado is False
    assert "geobr_setores" in captured_kwargs["source_ids"]
    assert "osm_vias" in captured_kwargs["source_ids"]
    assert "recorte" in captured_kwargs
    recorte = captured_kwargs["recorte"]
    assert recorte.tipo == "rm"
    assert recorte.id == "04501"
    assert len(recorte.codes) == 34
    assert recorte.rotulo == "RM de Belo Horizonte"

    log_text = dock.txt_log.toPlainText()
    assert "Metropolitan region: RM de Belo Horizonte — 34 municipalities" in log_text


def test_modo_municipio_on_carregar_continua_chamando_como_antes(dock, monkeypatch):
    captured_kwargs = {}
    def _fake_carregar_fontes(*args, **kwargs):
        captured_kwargs.update(kwargs)
        captured_kwargs["args"] = args
        return {"ok": ["geobr_setores"], "falhou": [], "pulou": []}

    osm_calls = []
    def _fake_iniciar_osm_vias(code, nome, gpkg, force):
        osm_calls.append((code, nome, gpkg, force))

    monkeypatch.setattr(diagnostico_dock.diagnostico, "carregar_fontes", _fake_carregar_fontes)
    monkeypatch.setattr(dock, "_iniciar_osm_vias", _fake_iniciar_osm_vias)
    monkeypatch.setattr(dock, "_info_municipio", lambda code: ("Belo Horizonte", (-44, -20, -43, -19)))

    dock.rad_muni.setChecked(True)
    dock.ed_muni.setText("3106200")
    dock.ed_gpkg.setText("/tmp/muni_test.gpkg")

    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    item.setCheckState(0, Qt.CheckState.Checked)
    vias_item = _find_tree_item_by_user_data(dock.tree, "osm_vias")
    vias_item.setCheckState(0, Qt.CheckState.Checked)

    dock._on_carregar()

    assert "recorte" in captured_kwargs
    recorte = captured_kwargs["recorte"]
    assert recorte.tipo == "municipio"
    assert recorte.id == "3106200"

    assert len(osm_calls) == 1
    assert osm_calls[0][0] == "3106200"
    assert "Municipality: Belo Horizonte (3106200)" in dock.txt_log.toPlainText()


def test_seis_modos_ui_e_tabela_d9(dock):
    from gisbr.gui.diagnostico_dock import ModoRecorte

    # Todos os 6 radios existem
    assert hasattr(dock, "rad_muni")
    assert hasattr(dock, "rad_micro")
    assert hasattr(dock, "rad_meso")
    assert hasattr(dock, "rad_rm")
    assert hasattr(dock, "rad_uf")
    assert hasattr(dock, "rad_macro_saude")
    assert not hasattr(dock, "rad_macro")

    # 1. Município: como hoje
    dock.rad_muni.setChecked(True)
    assert dock.modo_recorte == ModoRecorte.MUNICIPIO
    assert dock.cmb_muni.isEnabled() is True
    assert dock.cmb_uf.isEnabled() is True
    assert dock.cmb_rm.isEnabled() is False
    assert dock.lst_rm_munis.isEnabled() is False

    # 2. Micro: escolhe UF, lista regiões da UF, municípios
    dock.rad_micro.setChecked(True)
    assert dock.modo_recorte == ModoRecorte.MICRO
    assert dock.cmb_muni.isEnabled() is False
    assert dock.cmb_uf.isEnabled() is True
    assert dock.cmb_rm.isEnabled() is True
    assert dock.lst_rm_munis.isEnabled() is True
    assert dock.lbl_rm.text() == "Microregion:"

    # 3. Meso: escolhe UF, lista regiões da UF, municípios
    dock.rad_meso.setChecked(True)
    assert dock.modo_recorte == ModoRecorte.MESO
    assert dock.cmb_muni.isEnabled() is False
    assert dock.cmb_uf.isEnabled() is True
    assert dock.cmb_rm.isEnabled() is True
    assert dock.lst_rm_munis.isEnabled() is True
    assert dock.lbl_rm.text() == "Mesoregion:"

    # 4. RM: como hoje
    dock.rad_rm.setChecked(True)
    assert dock.modo_recorte == ModoRecorte.RM
    assert dock.cmb_muni.isEnabled() is False
    assert dock.cmb_uf.isEnabled() is True
    assert dock.cmb_rm.isEnabled() is True
    assert dock.lst_rm_munis.isEnabled() is True
    assert dock.lbl_rm.text() == "Metropolitan region:"

    # 5. Estado (UF): escolhe UF, cmb_rm desabilitado, lista todos municípios da UF
    dock.rad_uf.setChecked(True)
    assert dock.modo_recorte == ModoRecorte.UF
    assert dock.cmb_muni.isEnabled() is False
    assert dock.cmb_uf.isEnabled() is True
    assert dock.cmb_rm.isEnabled() is False
    assert dock.lst_rm_munis.isEnabled() is True
    assert dock.lbl_rm.text() == "State:"

    # 6. Macrorregião de saúde: UF habilitado, cmb_rm habilitado, lista municípios
    dock.rad_macro_saude.setChecked(True)
    assert dock.modo_recorte == ModoRecorte.MACRO_SAUDE
    assert dock.cmb_muni.isEnabled() is False
    assert dock.cmb_uf.isEnabled() is True
    assert dock.cmb_rm.isEnabled() is True
    assert dock.lst_rm_munis.isEnabled() is True
    assert dock.lbl_rm.text() == "Health macroregion:"


def test_modo_micro_on_carregar_monta_recorte_certo(dock, monkeypatch):
    captured_kwargs = {}
    def _fake_carregar_fontes(*args, **kwargs):
        captured_kwargs.update(kwargs)
        captured_kwargs["source_ids"] = args[0]
        return {"ok": ["geobr_setores"], "falhou": [], "pulou": []}

    monkeypatch.setattr(diagnostico_dock.diagnostico, "carregar_fontes", _fake_carregar_fontes)

    dock.rad_micro.setChecked(True)
    idx_mg = dock.cmb_uf.findData("MG")
    dock.cmb_uf.setCurrentIndex(idx_mg)

    # Microrregião de Belo Horizonte (31030)
    idx_bh = dock.cmb_rm.findData("31030")
    assert idx_bh != -1
    dock.cmb_rm.setCurrentIndex(idx_bh)

    assert dock.lst_rm_munis.count() == 24
    assert "24" in dock.lbl_rm_munis_count.text()

    dock.ed_gpkg.setText("/tmp/micro_test.gpkg")
    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    item.setCheckState(0, Qt.CheckState.Checked)

    dock._on_carregar()

    assert "recorte" in captured_kwargs
    recorte = captured_kwargs["recorte"]
    assert recorte.tipo == "micro"
    assert recorte.id == "31030"
    assert len(recorte.codes) == 24
    assert len(recorte.nomes) == 24
    assert recorte.rotulo == "Microrregião de Belo Horizonte"
    assert recorte.sufixo == "micro31030"
    assert recorte.nome_camada_limite == "micro_31030"

    log_text = dock.txt_log.toPlainText()
    assert "Microregion: Microrregião de Belo Horizonte — 24 municipalities" in log_text


def test_modo_meso_on_carregar_monta_recorte_certo(dock, monkeypatch):
    captured_kwargs = {}
    def _fake_carregar_fontes(*args, **kwargs):
        captured_kwargs.update(kwargs)
        captured_kwargs["source_ids"] = args[0]
        return {"ok": ["geobr_setores"], "falhou": [], "pulou": []}

    monkeypatch.setattr(diagnostico_dock.diagnostico, "carregar_fontes", _fake_carregar_fontes)

    dock.rad_meso.setChecked(True)
    idx_mg = dock.cmb_uf.findData("MG")
    dock.cmb_uf.setCurrentIndex(idx_mg)

    # Mesorregião Metropolitana de Belo Horizonte (3107)
    idx_meso = dock.cmb_rm.findData("3107")
    assert idx_meso != -1
    dock.cmb_rm.setCurrentIndex(idx_meso)

    assert dock.lst_rm_munis.count() == 105
    assert "105" in dock.lbl_rm_munis_count.text()

    dock.ed_gpkg.setText("/tmp/meso_test.gpkg")
    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    item.setCheckState(0, Qt.CheckState.Checked)

    dock._on_carregar()

    assert "recorte" in captured_kwargs
    recorte = captured_kwargs["recorte"]
    assert recorte.tipo == "meso"
    assert recorte.id == "3107"
    assert len(recorte.codes) == 105
    assert len(recorte.nomes) == 105
    assert recorte.rotulo == "Mesorregião Metropolitana de Belo Horizonte"
    assert recorte.sufixo == "meso3107"
    assert recorte.nome_camada_limite == "meso_3107"

    log_text = dock.txt_log.toPlainText()
    assert "Mesoregion: Mesorregião Metropolitana de Belo Horizonte — 105 municipalities" in log_text


def test_modo_uf_on_carregar_monta_recorte_certo(dock, monkeypatch):
    captured_kwargs = {}
    def _fake_carregar_fontes(*args, **kwargs):
        captured_kwargs.update(kwargs)
        captured_kwargs["source_ids"] = args[0]
        return {"ok": ["geobr_setores"], "falhou": [], "pulou": []}

    monkeypatch.setattr(diagnostico_dock.diagnostico, "carregar_fontes", _fake_carregar_fontes)

    dock.rad_uf.setChecked(True)
    idx_mg = dock.cmb_uf.findData("MG")
    dock.cmb_uf.setCurrentIndex(idx_mg)

    # cmb_rm fica desabilitado e lst_rm_munis recebe todos os municípios da UF
    assert dock.cmb_rm.isEnabled() is False
    assert dock.lst_rm_munis.count() == 853
    assert "853" in dock.lbl_rm_munis_count.text()

    dock.ed_gpkg.setText("/tmp/uf_test.gpkg")
    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    item.setCheckState(0, Qt.CheckState.Checked)

    dock._on_carregar()

    assert "recorte" in captured_kwargs
    recorte = captured_kwargs["recorte"]
    assert recorte.tipo == "uf"
    assert recorte.id == "MG"
    assert len(recorte.codes) == 853
    assert len(recorte.nomes) == 853
    assert recorte.rotulo == "Minas Gerais (MG)"
    assert recorte.sufixo == "ufmg"
    assert recorte.nome_camada_limite == "uf_mg"

    log_text = dock.txt_log.toPlainText()
    assert "State: Minas Gerais (MG) — 853 municipalities" in log_text


def test_modo_macro_saude_on_carregar_monta_recorte_certo(dock, monkeypatch):
    captured_kwargs = {}
    def _fake_carregar_fontes(*args, **kwargs):
        captured_kwargs.update(kwargs)
        captured_kwargs["source_ids"] = args[0]
        return {"ok": ["geobr_setores"], "falhou": [], "pulou": []}

    monkeypatch.setattr(diagnostico_dock.diagnostico, "carregar_fontes", _fake_carregar_fontes)

    dock.rad_macro_saude.setChecked(True)

    # com UF=MG, o combo tem 16 macros e o rótulo é "Health macroregion:"
    idx_mg = dock.cmb_uf.findData("MG")
    assert idx_mg != -1
    dock.cmb_uf.setCurrentIndex(idx_mg)

    assert dock.cmb_uf.isEnabled() is True
    assert dock.cmb_rm.count() == 16
    assert dock.lbl_rm.text() == "Health macroregion:"

    # selecionar 3103 lista BH e monta Recorte(tipo="macsaud", sufixo="macsaud3103")
    idx_macro = dock.cmb_rm.findData("3103")
    assert idx_macro != -1
    dock.cmb_rm.setCurrentIndex(idx_macro)

    items = [dock.lst_rm_munis.item(i).text() for i in range(dock.lst_rm_munis.count())]
    assert any("Belo Horizonte" in it and "3106200" in it for it in items)

    dock.ed_gpkg.setText("/tmp/macro_test.gpkg")
    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    item.setCheckState(0, Qt.CheckState.Checked)

    dock._on_carregar()

    assert "recorte" in captured_kwargs
    recorte = captured_kwargs["recorte"]
    assert recorte.tipo == "macsaud"
    assert recorte.id == "3103"
    assert recorte.sufixo == "macsaud3103"
    assert recorte.nome_camada_limite == "macsaud_3103"
    assert "3106200" in recorte.codes


def test_novos_modos_on_carregar_sem_selecao_valida_mensagem(dock):
    dock.ed_gpkg.setText("/tmp/val_test.gpkg")
    item = _find_tree_item_by_user_data(dock.tree, "geobr_setores")
    item.setCheckState(0, Qt.CheckState.Checked)

    # Micro sem seleção
    dock.rad_micro.setChecked(True)
    dock.cmb_rm.setCurrentIndex(-1)
    dock._on_carregar()
    assert "Select a microregion" in dock.txt_log.toPlainText()

    # Meso sem seleção
    dock.rad_meso.setChecked(True)
    dock.cmb_rm.setCurrentIndex(-1)
    dock._on_carregar()
    assert "Select a mesoregion" in dock.txt_log.toPlainText()

    # UF sem seleção
    dock.rad_uf.setChecked(True)
    dock.cmb_uf.setCurrentIndex(0)
    dock._on_carregar()
    assert "Select a state" in dock.txt_log.toPlainText()

    # Macro de saúde sem seleção
    dock.rad_macro_saude.setChecked(True)
    dock.cmb_rm.setCurrentIndex(-1)
    dock._on_carregar()
    assert "Select a health macroregion" in dock.txt_log.toPlainText()


def test_desabilitar_fontes_por_escala_e_cobertura(dock):
    item_sicar = _find_tree_item_by_user_data(dock.tree, "sicar_imoveis")
    item_sgb = _find_tree_item_by_user_data(dock.tree, "sgb_rios")
    item_osm = _find_tree_item_by_user_data(dock.tree, "osm_vias")
    item_dnit = _find_tree_item_by_user_data(dock.tree, "dnit_snv")
    item_der = _find_tree_item_by_user_data(dock.tree, "der_mg_rodovias")

    assert item_sicar is not None
    assert item_sgb is not None
    assert item_osm is not None
    assert item_dnit is not None
    assert item_der is not None

    # Inicialmente em Município, tudo está habilitado
    assert bool(item_sicar.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(item_sgb.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(item_osm.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(item_dnit.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(item_der.flags() & Qt.ItemFlag.ItemIsEnabled) is True

    # 1. em Estado, sicar_imoveis, sgb_rios e osm_vias ficam desabilitados, e dnit_snv fica habilitado;
    dock.rad_uf.setChecked(True)
    idx_mg = dock.cmb_uf.findData("MG")
    assert idx_mg != -1
    dock.cmb_uf.setCurrentIndex(idx_mg)

    assert bool(item_sicar.flags() & Qt.ItemFlag.ItemIsEnabled) is False
    assert item_sicar.checkState(0) == Qt.CheckState.Unchecked
    assert item_sicar.toolTip(0) != ""

    assert bool(item_sgb.flags() & Qt.ItemFlag.ItemIsEnabled) is False
    assert item_sgb.checkState(0) == Qt.CheckState.Unchecked
    assert item_sgb.toolTip(0) != ""

    assert bool(item_osm.flags() & Qt.ItemFlag.ItemIsEnabled) is False
    assert item_osm.checkState(0) == Qt.CheckState.Unchecked
    assert item_osm.toolTip(0) != ""

    assert bool(item_dnit.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(item_der.flags() & Qt.ItemFlag.ItemIsEnabled) is True

    log_text = dock.txt_log.toPlainText()
    assert "sicar_imoveis" in log_text
    assert "osm_vias" in log_text

    # 2. em Estado=SE, der_mg_rodovias fica desabilitado;
    dock.rad_uf.setChecked(True)
    idx_se = dock.cmb_uf.findData("SE")
    assert idx_se != -1
    dock.cmb_uf.setCurrentIndex(idx_se)
    assert bool(item_der.flags() & Qt.ItemFlag.ItemIsEnabled) is False
    assert item_der.checkState(0) == Qt.CheckState.Unchecked
    assert item_der.toolTip(0) != ""

    # 3. de volta a Município, tudo reabilita.
    dock.rad_muni.setChecked(True)
    assert bool(item_sicar.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(item_sgb.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(item_osm.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(item_dnit.flags() & Qt.ItemFlag.ItemIsEnabled) is True
    assert bool(item_der.flags() & Qt.ItemFlag.ItemIsEnabled) is True


def test_modo_brasil_ui_e_habilita_so_fontes_pais(dock):
    from gisbr.gui.diagnostico_dock import ModoRecorte
    from gisbr.core.sources import SOURCES

    assert ModoRecorte.BRASIL.value == "pais"
    assert hasattr(dock, "rad_brasil")
    assert dock.cmb_uf.currentData() == ""

    # Seleciona Brasil com UF vazia: não quebra e desabilita controles de local
    dock.rad_brasil.setChecked(True)
    assert dock.modo_recorte == ModoRecorte.BRASIL

    assert dock.cmb_uf.isEnabled() is False
    assert dock.lbl_uf.isEnabled() is False
    assert dock.cmb_muni.isEnabled() is False
    assert dock.ed_muni.isEnabled() is False
    assert dock.lbl_muni.isEnabled() is False
    assert dock.lbl_ed_muni.isEnabled() is False
    assert dock.cmb_rm.isEnabled() is False
    assert dock.lbl_rm.isEnabled() is False
    assert dock.lst_rm_munis.isEnabled() is False
    assert dock.lbl_rm_munis_count.isEnabled() is False

    # Na árvore, só fontes com escala_max == "pais" ficam habilitadas
    fontes_pais = 0
    fontes_nao_pais = 0
    for s in SOURCES:
        if s.get("protocolo") == "basemap":
            continue
        item = _find_tree_item_by_user_data(dock.tree, s["id"])
        assert item is not None
        habilitado = bool(item.flags() & Qt.ItemFlag.ItemIsEnabled)
        if s.get("escala_max") == "pais":
            assert habilitado is True, f"{s['id']} deveria estar habilitada em Brasil"
            fontes_pais += 1
        else:
            assert habilitado is False, f"{s['id']} deveria estar desabilitada em Brasil"
            assert item.checkState(0) == Qt.CheckState.Unchecked
            assert item.toolTip(0) != ""
            fontes_nao_pais += 1

    assert fontes_pais > 0
    assert fontes_nao_pais > 0

    # Voltar para Município reabilita UF e município
    dock.rad_muni.setChecked(True)
    assert dock.cmb_uf.isEnabled() is True
    assert dock.cmb_muni.isEnabled() is True


def test_modo_brasil_on_carregar_repassa_recorte_pais(dock, monkeypatch):
    captured = {}

    def _fake_carregar_fontes(*args, **kwargs):
        captured["source_ids"] = args[0]
        captured.update(kwargs)
        return {"ok": ["dnit_snv"], "falhou": [], "pulou": []}

    monkeypatch.setattr(diagnostico_dock.diagnostico, "carregar_fontes", _fake_carregar_fontes)

    dock.rad_brasil.setChecked(True)

    # Sem GeoPackage nem fonte: bloqueia com aviso
    dock._on_carregar()
    assert captured == {}
    assert "Specify GeoPackage and at least 1 source." in dock.txt_log.toPlainText()

    # Com GeoPackage e fonte pais selecionada: repassa recorte pais
    dock.ed_gpkg.setText("/tmp/brasil_test.gpkg")
    item_dnit = _find_tree_item_by_user_data(dock.tree, "dnit_snv")
    assert item_dnit is not None
    item_dnit.setCheckState(0, Qt.CheckState.Checked)

    dock._on_carregar()

    assert captured["source_ids"] == ["dnit_snv"]
    assert captured["code_muni"] == "paisbr"
    assert captured["nome_muni"] == "Brasil"
    assert captured["bbox"] is None
    recorte = captured["recorte"]
    assert recorte.tipo == "pais"
    assert recorte.id == "br"
    assert recorte.sufixo == "paisbr"
    assert recorte.nome == "Brasil"
    assert recorte.codes == []

    assert (
        "Brazil — national download; large sources can take several minutes."
        in dock.txt_log.toPlainText()
    )








def test_construir_dock_nao_chama_catalog_censo(qgis_app, monkeypatch):
    chamadas = []
    monkeypatch.setattr(catalog_censo, "available_years",
                        lambda: chamadas.append("y") or [2010])
    monkeypatch.setattr(catalog_censo, "available_datasets_por_ano",
                        lambda: chamadas.append("d") or {2010: ["Basico"]})
    monkeypatch.setattr(
        diagnostico_dock, "QSettings", lambda *args, **kwargs: MemoryQSettings()
    )
    d = DiagnosticoDock(iface=None)
    assert chamadas == []
    assert d.cmb_censo_ano.count() == 0

    d.visibilityChanged.emit(True)
    assert chamadas == ["y", "d"]
    assert d.cmb_censo_ano.count() == 1
    assert d._get_checked_censo_datasets() == ["Basico"]

    # ocultar e mostrar de novo nao recarrega
    d.visibilityChanged.emit(False)
    d.visibilityChanged.emit(True)
    assert chamadas == ["y", "d"]


def test_carregar_garante_censo_carregado(qgis_app, monkeypatch):
    chamadas = []
    monkeypatch.setattr(catalog_censo, "available_years",
                        lambda: chamadas.append("y") or [2010])
    monkeypatch.setattr(catalog_censo, "available_datasets_por_ano",
                        lambda: {2010: ["Basico"]})
    monkeypatch.setattr(
        diagnostico_dock, "QSettings", lambda *args, **kwargs: MemoryQSettings()
    )
    d = DiagnosticoDock(iface=None)
    d._garantir_censo_ui()
    d._garantir_censo_ui()
    assert chamadas == ["y"]
