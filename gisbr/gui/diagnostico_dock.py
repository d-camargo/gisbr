# -*- coding: utf-8 -*-
"""Painel (dock) do diagnostico (ARQUITETURA.md §3.4).

Permite ao usuario escolher o municipio, selecionar as fontes de dados ativas,
definir o caminho de destino do GeoPackage e carregar os dados.
"""
import os
from enum import Enum

from qgis.gui import QgsDockWidget
from qgis.PyQt.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLineEdit,
    QTreeWidget, QTreeWidgetItem, QCheckBox, QPushButton, QFileDialog,
    QLabel, QPlainTextEdit, QComboBox, QCompleter, QGroupBox, QListWidget,
    QListWidgetItem, QTabWidget, QProgressBar, QApplication,
    QRadioButton, QButtonGroup)
from qgis.PyQt.QtCore import Qt, QCoreApplication, QSettings
from qgis.core import QgsApplication, QgsProject, QgsProcessingFeedback, QgsVectorLayer
from ..core.sources import SOURCES
from ..core import (diagnostico, catalog_censo, censo_join, osm_pipeline,
                    regioes_metropolitanas, divisao_regional, macro_saude, constants)
from ..core.recorte import Recorte
from ..core.osm_task import OsmNetworkTask


class ModoRecorte(Enum):
    MUNICIPIO = "municipio"
    MICRO = "micro"
    MESO = "meso"
    RM = "rm"
    UF = "uf"
    MACRO_SAUDE = "macro_saude"
    BRASIL = "pais"


class _LogFeedback(QgsProcessingFeedback):
    """Feedback que espelha as mensagens do motor no log do painel.

    Sem isso o motor roda com feedback=None e avisos importantes (tamanho dos
    downloads do censobr, backend Parquet ausente, join que casou 0 setores)
    nunca chegam ao usuario do painel.

    `progress_bar` e opcional — sem ela, o comportamento segue igual ao de
    antes (so log). Com ela, `setProgress`/`setProgressText` atualizam a
    barra e chamam `processEvents()` para a interface repintar durante o
    carregamento sincrono (e para o botao "Cancelar" conseguir reagir a
    clique no meio da chamada) — mesmo truque em `pushInfo`.
    """

    def __init__(self, log_widget, progress_bar=None):
        super().__init__()
        self._log = log_widget
        self._progress_bar = progress_bar

    def pushInfo(self, message):
        self._log.appendPlainText(message)
        QCoreApplication.processEvents()

    def pushWarning(self, message):
        self._log.appendPlainText(self.tr("Warning: {message}").format(message=message))
        QCoreApplication.processEvents()

    def setProgress(self, pct):
        super().setProgress(pct)
        if self._progress_bar is not None:
            self._progress_bar.setValue(int(pct))
        QCoreApplication.processEvents()

    def setProgressText(self, texto):
        super().setProgressText(texto)
        if self._progress_bar is not None:
            self._progress_bar.setFormat("{} — %p%".format(texto) if texto else "%p%")
        QCoreApplication.processEvents()

_EIXO_NOMES = {
    "transportes": QCoreApplication.translate("GisBR", "1. Transport"),
    "saneamento": QCoreApplication.translate("GisBR", "2. Drainage & Sanitation"),
    "demografia": QCoreApplication.translate("GisBR", "3. Demography"),
    "ambiental": QCoreApplication.translate("GisBR", "4. Environment"),
    "educacao": QCoreApplication.translate("GisBR", "5. Education"),
    "saude": QCoreApplication.translate("GisBR", "6. Health"),
    "urbano": QCoreApplication.translate("GisBR", "7. Urban"),
    "pol-admin": QCoreApplication.translate("GisBR", "8. Administrative"),
    "agropecuaria": QCoreApplication.translate("GisBR", "9. Agriculture & Livestock"),
}

_UFS = [
    ("AC", "Acre"), ("AL", "Alagoas"), ("AP", "Amapa"), ("AM", "Amazonas"),
    ("BA", "Bahia"), ("CE", "Ceara"), ("DF", "Distrito Federal"),
    ("ES", "Espirito Santo"), ("GO", "Goias"), ("MA", "Maranhao"),
    ("MT", "Mato Grosso"), ("MS", "Mato Grosso do Sul"), ("MG", "Minas Gerais"),
    ("PA", "Para"), ("PB", "Paraiba"), ("PR", "Parana"), ("PE", "Pernambuco"),
    ("PI", "Piaui"), ("RJ", "Rio de Janeiro"), ("RN", "Rio Grande do Norte"),
    ("RS", "Rio Grande do Sul"), ("RO", "Rondonia"), ("RR", "Roraima"),
    ("SC", "Santa Catarina"), ("SP", "Sao Paulo"), ("SE", "Sergipe"),
    ("TO", "Tocantins"),
]

TAB_LOCAL, TAB_FONTES, TAB_CENSO, TAB_SALVAR, TAB_LOG = 0, 1, 2, 3, 4


class DiagnosticoDock(QgsDockWidget):
    def __init__(self, iface, parent=None):
        super().__init__("GISBR", parent)
        self.iface = iface
        self._munis = {}
        self._feedback_atual = None
        # Fonte `osm_vias` roda em segundo plano via `OsmNetworkTask` (não
        # trava a UI enquanto baixa/calcula a rede); `_task_osm` é a task
        # viva (ou `None`), e `_osm_code`/`_osm_nome`/`_osm_gpkg` guardam o
        # contexto que `_on_osm_concluida(dados)` precisa (a task só devolve
        # `dados`).
        self._task_osm = None
        self._osm_code = None
        self._osm_nome = None
        self._osm_gpkg = None
        # Catalogo do censobr (rede) so e carregado quando o dock aparece pela
        # primeira vez (ou quando o usuario carrega fontes), nao ao abrir o QGIS.
        self._censo_ui_pronto = False
        self._censo_datasets_by_year = {}
        self._saved_checked_ds = set()
        self._build_ui()
        self.visibilityChanged.connect(self._on_visibility_changed)

    def _build_ui(self):
        central = QWidget()
        layout = QVBoxLayout(central)

        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)

        self.tabs.addTab(self._build_tab_local(), self.tr("Location"))
        self.tabs.addTab(self._build_tab_fontes(), self.tr("Sources"))
        self.tabs.addTab(self._build_tab_censo(), self.tr("Census"))
        self.tabs.addTab(self._build_tab_salvar(), self.tr("Output"))
        self.tabs.addTab(self._build_tab_log(), self.tr("Log"))

        layout.addWidget(self.tabs, 1)

        # 5) Botao Carregar
        self.btn_carregar = QPushButton(self.tr("Load selected"))
        self.btn_carregar.clicked.connect(self._on_carregar)
        layout.addWidget(self.btn_carregar)

        self._init_mapbiomas_ui()

        self.tree.itemChanged.connect(self._on_tree_item_changed)
        self._atualizar_aba_censo()
        self._atualizar_mapbiomas_ano()
        self._atualizar_fontes_disponiveis()

        self.setWidget(central)

    def _build_tab_local(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        # 1.0) Modo de recorte (7 modos: Municipio, Micro, Meso, RM, Estado, Macro saúde, Brasil)
        mode_grid = QGridLayout()
        self.grp_modo = QButtonGroup(widget)
        self.rad_muni = QRadioButton(self.tr("Municipality"))
        self.rad_micro = QRadioButton(self.tr("Microregion"))
        self.rad_meso = QRadioButton(self.tr("Mesoregion"))
        self.rad_rm = QRadioButton(self.tr("Metropolitan region"))
        self.rad_uf = QRadioButton(self.tr("State"))
        self.rad_macro_saude = QRadioButton(self.tr("Health macroregion"))
        self.rad_brasil = QRadioButton(self.tr("Brazil"))

        self.grp_modo.addButton(self.rad_muni)
        self.grp_modo.addButton(self.rad_micro)
        self.grp_modo.addButton(self.rad_meso)
        self.grp_modo.addButton(self.rad_rm)
        self.grp_modo.addButton(self.rad_uf)
        self.grp_modo.addButton(self.rad_macro_saude)
        self.grp_modo.addButton(self.rad_brasil)

        mode_grid.addWidget(self.rad_muni, 0, 0)
        mode_grid.addWidget(self.rad_micro, 0, 1)
        mode_grid.addWidget(self.rad_meso, 1, 0)
        mode_grid.addWidget(self.rad_rm, 1, 1)
        mode_grid.addWidget(self.rad_uf, 2, 0)
        mode_grid.addWidget(self.rad_macro_saude, 2, 1)
        mode_grid.addWidget(self.rad_brasil, 3, 0)
        layout.addLayout(mode_grid)

        self.rad_muni.toggled.connect(self._on_modo_changed)
        self.rad_micro.toggled.connect(self._on_modo_changed)
        self.rad_meso.toggled.connect(self._on_modo_changed)
        self.rad_rm.toggled.connect(self._on_modo_changed)
        self.rad_uf.toggled.connect(self._on_modo_changed)
        self.rad_macro_saude.toggled.connect(self._on_modo_changed)
        self.rad_brasil.toggled.connect(self._on_modo_changed)

        # 1.1) Estado (UF)
        self.lbl_uf = QLabel(self.tr("State:"))
        layout.addWidget(self.lbl_uf)
        self.cmb_uf = QComboBox()
        self.cmb_uf.addItem(self.tr("— select —"), "")
        for sig, nom in _UFS:
            self.cmb_uf.addItem("{} - {}".format(sig, nom), sig)
        self.cmb_uf.currentIndexChanged.connect(self._on_uf_changed)
        layout.addWidget(self.cmb_uf)

        # 1.2) Municipio
        self.lbl_muni = QLabel(self.tr("Municipality:"))
        layout.addWidget(self.lbl_muni)
        self.cmb_muni = QComboBox()
        self.cmb_muni.currentIndexChanged.connect(self._on_muni_changed)
        self.cmb_muni.setEditable(True)
        self.cmb_muni.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        _comp = self.cmb_muni.completer()
        _comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        _comp.setFilterMode(Qt.MatchFlag.MatchContains)
        _comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        layout.addWidget(self.cmb_muni)

        # 1.3) Codigo do Municipio (IBGE 7 digitos)
        self.lbl_ed_muni = QLabel(self.tr("IBGE code (optional / filled by selection):"))
        layout.addWidget(self.lbl_ed_muni)
        self.ed_muni = QLineEdit()
        self.ed_muni.setPlaceholderText(self.tr("Ex: 3106200"))
        layout.addWidget(self.ed_muni)

        # 1.4) Entidade regional / agregada (grupo de agregacao reutilizado)
        self.lbl_rm = QLabel(self.tr("Metropolitan region:"))
        layout.addWidget(self.lbl_rm)
        self.cmb_rm = QComboBox()
        self.cmb_rm.currentIndexChanged.connect(self._on_rm_changed)
        layout.addWidget(self.cmb_rm)

        self.lbl_rm_munis_count = QLabel(self.tr("0 municipalities"))
        self.lbl_rm_count = self.lbl_rm_munis_count
        layout.addWidget(self.lbl_rm_munis_count)

        self.lst_rm_munis = QListWidget()
        self.lst_rm_munis.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        layout.addWidget(self.lst_rm_munis)

        self.rad_muni.setChecked(True)
        self._update_modo_ui()

        layout.addStretch()
        return widget

    @property
    def modo_recorte(self) -> ModoRecorte:
        if self.rad_rm.isChecked():
            return ModoRecorte.RM
        if self.rad_micro.isChecked():
            return ModoRecorte.MICRO
        if self.rad_meso.isChecked():
            return ModoRecorte.MESO
        if self.rad_uf.isChecked():
            return ModoRecorte.UF
        if self.rad_macro_saude.isChecked():
            return ModoRecorte.MACRO_SAUDE
        if self.rad_brasil.isChecked():
            return ModoRecorte.BRASIL
        return ModoRecorte.MUNICIPIO

    def _update_modo_ui(self):
        modo = self.modo_recorte
        is_muni = (modo == ModoRecorte.MUNICIPIO)
        is_brasil = (modo == ModoRecorte.BRASIL)

        self.lbl_muni.setEnabled(is_muni)
        self.cmb_muni.setEnabled(is_muni)
        self.lbl_ed_muni.setEnabled(is_muni)
        self.ed_muni.setEnabled(is_muni)

        self.lbl_uf.setEnabled(not is_brasil)
        self.cmb_uf.setEnabled(not is_brasil)

        rm_combo_enabled = modo in (ModoRecorte.RM, ModoRecorte.MICRO, ModoRecorte.MESO, ModoRecorte.MACRO_SAUDE)
        self.lbl_rm.setEnabled(rm_combo_enabled)
        self.cmb_rm.setEnabled(rm_combo_enabled)

        lista_enabled = (not is_muni) and (not is_brasil)
        self.lbl_rm_munis_count.setEnabled(lista_enabled)
        self.lst_rm_munis.setEnabled(lista_enabled)

        if modo == ModoRecorte.MICRO:
            self.lbl_rm.setText(self.tr("Microregion:"))
        elif modo == ModoRecorte.MESO:
            self.lbl_rm.setText(self.tr("Mesoregion:"))
        elif modo == ModoRecorte.MACRO_SAUDE:
            self.lbl_rm.setText(self.tr("Health macroregion:"))
        elif modo == ModoRecorte.UF:
            self.lbl_rm.setText(self.tr("State:"))
        else:
            self.lbl_rm.setText(self.tr("Metropolitan region:"))

    def _on_modo_changed(self):
        sender = self.sender()
        if sender and hasattr(sender, "isChecked") and not sender.isChecked():
            return

        self._update_modo_ui()

        modo = self.modo_recorte
        if modo == ModoRecorte.MUNICIPIO:
            self.cmb_rm.blockSignals(True)
            self.cmb_rm.clear()
            self.cmb_rm.blockSignals(False)
            self.lst_rm_munis.clear()
            self.lbl_rm_munis_count.setText(self.tr("0 municipalities"))
        else:
            self.cmb_muni.blockSignals(True)
            self.cmb_muni.clear()
            self.cmb_muni.blockSignals(False)
            self.ed_muni.clear()
            self._munis = {}

        self._on_uf_changed()

    def _on_rm_changed(self):
        modo = self.modo_recorte
        id_sel = self.cmb_rm.currentData()
        self.lst_rm_munis.clear()
        if not id_sel:
            self.lbl_rm_munis_count.setText(self.tr("0 municipalities"))
            self._atualizar_fontes_disponiveis()
            return

        if modo == ModoRecorte.RM:
            rm = regioes_metropolitanas.por_id(id_sel)
            if not rm:
                self.lbl_rm_munis_count.setText(self.tr("0 municipalities"))
                self._atualizar_fontes_disponiveis()
                return
            munis = rm.get("municipios", [])
        elif modo in (ModoRecorte.MICRO, ModoRecorte.MESO):
            munis = divisao_regional.municipios(modo.value, id_sel)
        elif modo == ModoRecorte.MACRO_SAUDE:
            munis = macro_saude.municipios(id_sel)
        elif modo == ModoRecorte.UF:
            uf = self.cmb_uf.currentData()
            munis = divisao_regional.municipios("uf", uf) if uf else []
        else:
            munis = []

        for code, nome in sorted(munis, key=lambda m: m[1]):
            self.lst_rm_munis.addItem("{} ({})".format(nome, code))

        self.lbl_rm_munis_count.setText(
            self.tr("{count} municipalities").format(count=len(munis))
        )
        self._atualizar_fontes_disponiveis()

    def _build_tab_fontes(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        # 2) Arvore de fontes
        layout.addWidget(QLabel(self.tr("Data sources:")))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel(self.tr("Axes and layers"))
        
        # Agrupar fontes por eixo, na ORDEM definida em _EIXO_NOMES (1..8)
        sources_por_eixo = {}
        for s in SOURCES:
            if s.get("protocolo") == "basemap":
                continue
            sources_por_eixo.setdefault(s.get("eixo", "outros"), []).append(s)

        ordem = list(_EIXO_NOMES) + [e for e in sources_por_eixo if e not in _EIXO_NOMES]
        for eixo_id in ordem:
            fontes = sources_por_eixo.get(eixo_id)
            if not fontes:
                continue
            eixo_nome = _EIXO_NOMES.get(eixo_id, eixo_id.capitalize())
            parent_item = QTreeWidgetItem(self.tree, [eixo_nome])
            for s in fontes:
                child_item = QTreeWidgetItem(parent_item, [s.get("nome", s["id"])])
                child_item.setFlags(child_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                child_item.setCheckState(0, Qt.CheckState.Unchecked)
                child_item.setData(0, Qt.ItemDataRole.UserRole, s["id"])

        self.tree.expandAll()
        layout.addWidget(self.tree)

        mapbiomas_layout = QHBoxLayout()
        mapbiomas_label = QLabel(QCoreApplication.translate("GisBR", "MapBiomas year:"))
        self.cmb_mapbiomas_ano = QComboBox()
        mapbiomas_layout.addWidget(mapbiomas_label)
        mapbiomas_layout.addWidget(self.cmb_mapbiomas_ano)
        mapbiomas_layout.addStretch()
        layout.addLayout(mapbiomas_layout)

        return widget

    def _build_tab_censo(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        # 2.1) Grupo Censo (censobr) (D7)
        self.grp_censo = QGroupBox(self.tr("Attach Census tables to census tracts (censobr)"))
        self.grp_censo.setCheckable(True)
        self.grp_censo.setChecked(False)
        grp_censo_layout = QVBoxLayout(self.grp_censo)

        grp_censo_layout.addWidget(QLabel(self.tr("Census year:")))
        self.cmb_censo_ano = QComboBox()
        grp_censo_layout.addWidget(self.cmb_censo_ano)

        grp_censo_layout.addWidget(QLabel(self.tr("Tables / Datasets:")))
        self.lst_censo_datasets = QListWidget()
        grp_censo_layout.addWidget(self.lst_censo_datasets)

        layout.addWidget(self.grp_censo)

        return widget

    def _build_tab_salvar(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        # 3) Destino GeoPackage
        layout.addWidget(QLabel(self.tr("GeoPackage destination:")))
        gpkg_layout = QHBoxLayout()
        self.ed_gpkg = QLineEdit()
        self.ed_gpkg.setPlaceholderText(self.tr("Path to .gpkg file"))
        gpkg_layout.addWidget(self.ed_gpkg)
        btn_gpkg = QPushButton("...")
        btn_gpkg.clicked.connect(self._on_choose_gpkg)
        gpkg_layout.addWidget(btn_gpkg)
        layout.addLayout(gpkg_layout)

        # 3.1) Pasta de downloads manuais (fontes protocolo "arquivo")
        layout.addWidget(QLabel(self.tr("Manual downloads folder:")))
        manual_layout = QHBoxLayout()
        self.ed_manual_folder = QLineEdit()
        self.ed_manual_folder.setReadOnly(True)
        self.ed_manual_folder.setText(diagnostico._pasta_downloads_manuais())
        self.ed_manual_folder.setPlaceholderText(self.tr("Path to manual downloads folder (optional)"))
        manual_layout.addWidget(self.ed_manual_folder)
        btn_manual = QPushButton("...")
        btn_manual.clicked.connect(self._on_choose_manual_folder)
        manual_layout.addWidget(btn_manual)
        layout.addLayout(manual_layout)

        # 4) Basemap satelite
        self.chk_satelite = QCheckBox(self.tr("Add satellite basemap"))
        layout.addWidget(self.chk_satelite)

        self.chk_atualizar = QCheckBox(self.tr("Update already-downloaded layers (re-download)"))
        layout.addWidget(self.chk_atualizar)

        layout.addStretch()

        return widget

    def _build_tab_log(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        # 6) PlainTextEdit para log
        layout.addWidget(QLabel(self.tr("Execution log:")))
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        layout.addWidget(self.txt_log)

        # 6.1) Barra de progresso + botao Cancelar — escondidos fora da
        # execucao.
        progress_layout = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setVisible(False)
        progress_layout.addWidget(self.progress_bar, 1)
        self.btn_cancelar = QPushButton(self.tr("Cancel"))
        self.btn_cancelar.setVisible(False)
        self.btn_cancelar.clicked.connect(self._on_cancelar)
        progress_layout.addWidget(self.btn_cancelar)
        layout.addLayout(progress_layout)

        return widget

    def _on_choose_gpkg(self):
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Select GeoPackage"), "", "GeoPackage (*.gpkg)"
        )
        if path:
            if not path.lower().endswith(".gpkg"):
                path += ".gpkg"
            self.ed_gpkg.setText(path)

    def _on_choose_manual_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, self.tr("Select Manual Downloads Folder"), ""
        )
        if folder:
            self.ed_manual_folder.setText(folder)
            QSettings().setValue(diagnostico._QSETTINGS_PASTA_MANUAL, folder)

    def _selected_source_ids(self):
        ids = []
        for i in range(self.tree.topLevelItemCount()):
            parent_item = self.tree.topLevelItem(i)
            for j in range(parent_item.childCount()):
                child = parent_item.child(j)
                if child.checkState(0) == Qt.CheckState.Checked:
                    source_id = child.data(0, Qt.ItemDataRole.UserRole)
                    if source_id:
                        ids.append(source_id)
        return ids

    def _find_tree_item(self, target_id):
        for i in range(self.tree.topLevelItemCount()):
            parent_item = self.tree.topLevelItem(i)
            for j in range(parent_item.childCount()):
                child = parent_item.child(j)
                if child.data(0, Qt.ItemDataRole.UserRole) == target_id:
                    return child
        return None

    def _recorte_previa(self) -> Recorte:
        modo = self.modo_recorte
        if modo == ModoRecorte.MUNICIPIO:
            return Recorte(tipo="municipio", id="", nome="", codes=[])
        if modo == ModoRecorte.BRASIL:
            return Recorte.de_pais()

        uf = self.cmb_uf.currentData() or ""
        sigla_uf = str(uf).upper() if uf else ""
        code_prefix = constants.UF_ABBREV_TO_CODE.get(sigla_uf, "")
        uf_dummy_codes = [f"{code_prefix}00000"] if code_prefix else []

        if modo == ModoRecorte.UF:
            return Recorte.de_agregado("uf", sigla_uf, sigla_uf, codes=uf_dummy_codes)

        if modo == ModoRecorte.RM:
            id_rm = self.cmb_rm.currentData()
            codes = regioes_metropolitanas.codes(id_rm) if id_rm else []
            if not codes and uf_dummy_codes:
                codes = uf_dummy_codes
            return Recorte.de_rm(str(id_rm or ""), "", codes=codes)

        if modo in (ModoRecorte.MICRO, ModoRecorte.MESO):
            id_reg = self.cmb_rm.currentData()
            codes = []
            if id_reg:
                munis = divisao_regional.municipios(modo.value, id_reg)
                codes = [c for c, _ in munis]
            if not codes and uf_dummy_codes:
                codes = uf_dummy_codes
            return Recorte.de_agregado(modo.value, str(id_reg or ""), "", codes=codes)

        if modo == ModoRecorte.MACRO_SAUDE:
            id_macro = self.cmb_rm.currentData()
            codes = []
            if id_macro:
                munis = macro_saude.municipios(id_macro)
                codes = [c for c, _ in munis]
            if not codes and uf_dummy_codes:
                codes = uf_dummy_codes
            return Recorte.de_agregado("macsaud", str(id_macro or ""), "", codes=codes)

        return Recorte(tipo="municipio", id="", nome="", codes=[])

    def _atualizar_fontes_disponiveis(self):
        if not hasattr(self, "tree"):
            return
        recorte = self._recorte_previa()
        desabilitadas = []
        for s in SOURCES:
            sid = s.get("id")
            if not sid:
                continue
            item = self._find_tree_item(sid)
            if not item:
                continue
            motivo = diagnostico._fora_do_recorte(s, recorte)
            if motivo:
                item.setCheckState(0, Qt.CheckState.Unchecked)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item.setToolTip(0, motivo)
                desabilitadas.append(sid)
            else:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEnabled)
                item.setToolTip(0, "")

        if desabilitadas:
            self._log(
                self.tr("Disabled sources: {sources} (disabled for current scale)").format(
                    sources=", ".join(desabilitadas)
                )
            )

    def _log(self, msg, focar=False):
        self.txt_log.appendPlainText(msg)
        if focar:
            self.tabs.setCurrentIndex(TAB_LOG)

    def _atualizar_aba_censo(self):
        habilitada = "geobr_setores" in self._selected_source_ids()
        self.tabs.setTabEnabled(TAB_CENSO, habilitada)
        tooltip = "" if habilitada else self.tr(
            "Select 'Setores censitarios (IBGE/geobr)' in the Sources tab to enable the Census options."
        )
        self.tabs.setTabToolTip(TAB_CENSO, tooltip)

    def _atualizar_mapbiomas_ano(self):
        habilitado = "mapbiomas_cobertura" in self._selected_source_ids()
        self.cmb_mapbiomas_ano.setEnabled(habilitado)

    def _on_tree_item_changed(self, item=None, column=0):
        self._atualizar_aba_censo()
        self._atualizar_mapbiomas_ano()

    def _init_mapbiomas_ui(self):
        mapbiomas_src = next((s for s in SOURCES if s.get("id") == "mapbiomas_cobertura"), {})
        years = mapbiomas_src.get("anos", list(range(1985, 2024)))
        default_ano = mapbiomas_src.get("ano_default", 2023)

        qs = QSettings()
        saved_ano = qs.value("gisbr/mapbiomas_ano", None)
        try:
            saved_ano_int = int(saved_ano) if saved_ano is not None else None
        except (ValueError, TypeError):
            saved_ano_int = None

        target_ano = saved_ano_int if (saved_ano_int is not None and saved_ano_int in years) else default_ano

        self.cmb_mapbiomas_ano.blockSignals(True)
        self.cmb_mapbiomas_ano.clear()
        target_idx = 0
        for idx, y in enumerate(years):
            self.cmb_mapbiomas_ano.addItem(str(y), y)
            if y == target_ano:
                target_idx = idx

        self.cmb_mapbiomas_ano.setCurrentIndex(target_idx)
        self.cmb_mapbiomas_ano.blockSignals(False)

        self.cmb_mapbiomas_ano.currentIndexChanged.connect(self._on_mapbiomas_ano_changed)
        self._atualizar_mapbiomas_ano()

    def _on_mapbiomas_ano_changed(self):
        ano = self.cmb_mapbiomas_ano.currentData()
        if ano is not None:
            QSettings().setValue("gisbr/mapbiomas_ano", int(ano))

    def _listar_municipios(self, uf_sigla):
        """{code(str): (nome, bbox)} dos municipios da UF via read_municipality."""
        import processing
        res = processing.run("gisbr:read_municipality", {
            "CODE": uf_sigla, "SIMPLIFIED": True, "OUTPUT": "TEMPORARY_OUTPUT",
        })
        layer = res["OUTPUT"]
        if isinstance(layer, str):
            from qgis.core import QgsVectorLayer
            layer = QgsProject.instance().mapLayer(layer) or QgsVectorLayer(layer, "m", "ogr")
        munis = {}
        for f in layer.getFeatures():
            code = str(f["code_muni"]).split(".")[0]
            nome = f["name_muni"]
            bb = f.geometry().boundingBox()
            munis[code] = (nome, (bb.xMinimum(), bb.yMinimum(),
                                  bb.xMaximum(), bb.yMaximum()))
        return munis

    def _on_uf_changed(self):
        uf = self.cmb_uf.currentData()
        modo = self.modo_recorte

        self.cmb_muni.blockSignals(True)
        self.cmb_muni.clear()
        self.cmb_muni.blockSignals(False)
        self.ed_muni.clear()
        self._munis = {}

        self.cmb_rm.blockSignals(True)
        self.cmb_rm.clear()
        self.cmb_rm.blockSignals(False)
        self.lst_rm_munis.clear()
        self.lbl_rm_munis_count.setText(self.tr("0 municipalities"))

        if not uf or modo == ModoRecorte.BRASIL:
            self._atualizar_fontes_disponiveis()
            return

        if modo == ModoRecorte.MUNICIPIO:
            self._log(self.tr("Loading municipalities of {uf}...").format(uf=uf))
            try:
                self._munis = self._listar_municipios(uf)
            except Exception as exc:
                self._log(self.tr("Failed to list municipalities: {error}").format(error=exc), focar=True)
                self._atualizar_fontes_disponiveis()
                return
            self.cmb_muni.blockSignals(True)
            for code in sorted(self._munis, key=lambda c: self._munis[c][0]):
                self.cmb_muni.addItem(self._munis[code][0], code)
            self.cmb_muni.setCurrentIndex(-1)
            self.cmb_muni.blockSignals(False)
            self._log(self.tr("{count} municipalities loaded.").format(count=len(self._munis)))

        elif modo == ModoRecorte.RM:
            rms = regioes_metropolitanas.listar_por_uf(uf)
            self.cmb_rm.blockSignals(True)
            for rm in rms:
                self.cmb_rm.addItem(rm["nome"], rm["id"])
            self.cmb_rm.setCurrentIndex(-1)
            self.cmb_rm.blockSignals(False)

        elif modo == ModoRecorte.MICRO:
            micros = divisao_regional.listar("micro", sigla_uf=uf)
            self.cmb_rm.blockSignals(True)
            for id_micro, nome_micro in micros:
                self.cmb_rm.addItem(nome_micro, id_micro)
            self.cmb_rm.setCurrentIndex(-1)
            self.cmb_rm.blockSignals(False)

        elif modo == ModoRecorte.MESO:
            mesos = divisao_regional.listar("meso", sigla_uf=uf)
            self.cmb_rm.blockSignals(True)
            for id_meso, nome_meso in mesos:
                self.cmb_rm.addItem(nome_meso, id_meso)
            self.cmb_rm.setCurrentIndex(-1)
            self.cmb_rm.blockSignals(False)

        elif modo == ModoRecorte.MACRO_SAUDE:
            macros = macro_saude.listar(uf)
            self.cmb_rm.blockSignals(True)
            for id_macro, nome_macro in macros:
                self.cmb_rm.addItem(nome_macro, id_macro)
            self.cmb_rm.setCurrentIndex(-1)
            self.cmb_rm.blockSignals(False)

        elif modo == ModoRecorte.UF:
            munis = divisao_regional.municipios("uf", uf)
            for code, nome in sorted(munis, key=lambda m: m[1]):
                self.lst_rm_munis.addItem("{} ({})".format(nome, code))
            self.lbl_rm_munis_count.setText(
                self.tr("{count} municipalities").format(count=len(munis))
            )

        self._atualizar_fontes_disponiveis()

    def _on_muni_changed(self):
        code = self.cmb_muni.currentData()
        if code:
            self.ed_muni.setText(str(code))

    def _info_municipio(self, code_muni):
        """Retorna (nome, bbox) do municipio via geobr read_municipality.
        bbox = (xmin, ymin, xmax, ymax) em EPSG:4674. Pode levantar excecao."""
        import processing
        res = processing.run("gisbr:read_municipality", {
            "CODE": str(code_muni), "SIMPLIFIED": True, "OUTPUT": "TEMPORARY_OUTPUT",
        })
        layer = res["OUTPUT"]
        if isinstance(layer, str):
            from qgis.core import QgsVectorLayer
            layer = QgsProject.instance().mapLayer(layer) or QgsVectorLayer(layer, "muni", "ogr")
        feats = list(layer.getFeatures())
        if not feats:
            raise ValueError(self.tr("Municipality {code} not found in geobr.").format(code=code_muni))
        if len(feats) > 1:
            raise ValueError(
                self.tr("Municipality code {code} did not filter the result ({count} features returned).")
                .format(code=code_muni, count=len(feats))
            )
        nome = feats[0]["name_muni"]
        ext = layer.extent()
        return nome, (ext.xMinimum(), ext.yMinimum(), ext.xMaximum(), ext.yMaximum())

    def _on_visibility_changed(self, visivel):
        if visivel:
            self._garantir_censo_ui()

    def _garantir_censo_ui(self):
        """Popula a UI do censo (consulta o catalogo) uma unica vez."""
        if self._censo_ui_pronto:
            return
        self._censo_ui_pronto = True
        self._init_censo_ui()

    def _init_censo_ui(self):
        self._censo_datasets_by_year = {}
        years = []
        try:
            years = catalog_censo.available_years()
            self._censo_datasets_by_year = catalog_censo.available_datasets_por_ano()
        except Exception as exc:
            years = [2000, 2010, 2022]
            fallback_ds = list(censo_join.DATASETS_FALLBACK)
            self._censo_datasets_by_year = {y: fallback_ds for y in years}
            self._log(
                self.tr("Failed to load censobr catalog ({error}); using fallback datasets.").format(error=exc)
            )

        if not years:
            years = [2000, 2010, 2022]
            fallback_ds = list(censo_join.DATASETS_FALLBACK)
            self._censo_datasets_by_year = {y: fallback_ds for y in years}

        years = sorted(list(years))

        qs = QSettings()
        saved_ano = qs.value("gisbr/censo_ano", None)
        saved_ds = qs.value("gisbr/censo_datasets", None)

        if saved_ds is None:
            self._saved_checked_ds = {"Basico"}
        elif isinstance(saved_ds, str):
            # QSettings (IniFormat) devolve lista como string "A, B"
            self._saved_checked_ds = {
                p.strip() for p in saved_ds.split(",") if p.strip()}
        else:
            try:
                self._saved_checked_ds = {str(p) for p in saved_ds}
            except TypeError:
                self._saved_checked_ds = set()

        default_ano = years[-1]
        try:
            saved_ano_int = int(saved_ano) if saved_ano is not None else None
        except (ValueError, TypeError):
            saved_ano_int = None

        target_ano = saved_ano_int if (saved_ano_int is not None and saved_ano_int in years) else default_ano

        self.cmb_censo_ano.blockSignals(True)
        self.cmb_censo_ano.clear()
        target_idx = 0
        for idx, y in enumerate(years):
            self.cmb_censo_ano.addItem(str(y), y)
            if y == target_ano:
                target_idx = idx

        self.cmb_censo_ano.setCurrentIndex(target_idx)
        self.cmb_censo_ano.blockSignals(False)

        self._repopular_censo_datasets(self._saved_checked_ds)

        self.cmb_censo_ano.currentIndexChanged.connect(self._on_censo_ano_changed)
        self.lst_censo_datasets.itemChanged.connect(self._on_censo_item_changed)

    def _get_checked_censo_datasets(self):
        checked = []
        for i in range(self.lst_censo_datasets.count()):
            item = self.lst_censo_datasets.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                checked.append(item.text())
        return checked

    def _repopular_censo_datasets(self, initial_checked):
        self.lst_censo_datasets.blockSignals(True)
        self.lst_censo_datasets.clear()
        ano = self.cmb_censo_ano.currentData()
        ds_list = self._censo_datasets_by_year.get(ano, [])
        for ds in ds_list:
            item = QListWidgetItem(ds, self.lst_censo_datasets)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            if ds in initial_checked:
                item.setCheckState(Qt.CheckState.Checked)
            else:
                item.setCheckState(Qt.CheckState.Unchecked)
        self.lst_censo_datasets.blockSignals(False)

    def _save_censo_settings(self):
        qs = QSettings()
        ano = self.cmb_censo_ano.currentData()
        if ano is not None:
            qs.setValue("gisbr/censo_ano", int(ano))
        datasets = self._get_checked_censo_datasets()
        qs.setValue("gisbr/censo_datasets", datasets)

    def _on_censo_ano_changed(self):
        checked_prev = set(self._get_checked_censo_datasets())
        self._repopular_censo_datasets(checked_prev)
        self._save_censo_settings()

    def _on_censo_item_changed(self, item):
        self._save_censo_settings()

    def _on_carregar(self):
        self.txt_log.clear()
        self._garantir_censo_ui()
        modo = self.modo_recorte
        gpkg = self.ed_gpkg.text().strip()
        ids = self._selected_source_ids()

        if modo == ModoRecorte.MUNICIPIO:
            code = self.ed_muni.text().strip()
            if not code or not gpkg or not ids:
                self._log(self.tr("Specify municipality, GeoPackage and at least 1 source."), focar=True)
                return
            try:
                if getattr(self, "_munis", None) and code in self._munis:
                    nome, bbox = self._munis[code]
                else:
                    nome, bbox = self._info_municipio(code)
            except Exception as exc:
                self._log(self.tr("Failed to resolve municipality: {error}").format(error=exc), focar=True)
                return
            recorte = Recorte.de_municipio(code, nome, bbox)
            self._log(self.tr("Municipality: {name} ({code})").format(name=nome, code=code), focar=True)
        elif modo == ModoRecorte.RM:
            id_rm = self.cmb_rm.currentData()
            rm = regioes_metropolitanas.por_id(id_rm) if id_rm else None
            if not id_rm or not rm:
                self._log(self.tr("Select a metropolitan region."), focar=True)
                return
            if not gpkg or not ids:
                self._log(self.tr("Specify GeoPackage and at least 1 source."), focar=True)
                return
            codes_rm = regioes_metropolitanas.codes(id_rm)
            nomes_rm = [nome for _code, nome in rm.get("municipios", [])]
            recorte = Recorte.de_rm(id_rm, rm["nome"], codes_rm, nomes=nomes_rm)
            code = recorte.sufixo
            nome = recorte.rotulo
            bbox = None
            self._log(self.tr("Metropolitan region: {rotulo} — {count} municipalities").format(
                rotulo=recorte.rotulo, count=len(recorte.codes)), focar=True)
        elif modo == ModoRecorte.MICRO:
            id_micro = self.cmb_rm.currentData()
            if not id_micro:
                self._log(self.tr("Select a microregion."), focar=True)
                return
            if not gpkg or not ids:
                self._log(self.tr("Specify GeoPackage and at least 1 source."), focar=True)
                return
            nome_micro = divisao_regional.nome("micro", id_micro)
            rotulo = f"Microrregião de {nome_micro}"
            munis = divisao_regional.municipios("micro", id_micro)
            codes = [c for c, _ in munis]
            nomes = [n for _, n in munis]
            recorte = Recorte.de_agregado("micro", str(id_micro), rotulo, codes, nomes=nomes)
            code = recorte.sufixo
            nome = recorte.rotulo
            bbox = None
            self._log(self.tr("Microregion: {rotulo} — {count} municipalities").format(
                rotulo=recorte.rotulo, count=len(recorte.codes)), focar=True)
        elif modo == ModoRecorte.MESO:
            id_meso = self.cmb_rm.currentData()
            if not id_meso:
                self._log(self.tr("Select a mesoregion."), focar=True)
                return
            if not gpkg or not ids:
                self._log(self.tr("Specify GeoPackage and at least 1 source."), focar=True)
                return
            nome_meso = divisao_regional.nome("meso", id_meso)
            rotulo = f"Mesorregião {nome_meso}"
            munis = divisao_regional.municipios("meso", id_meso)
            codes = [c for c, _ in munis]
            nomes = [n for _, n in munis]
            recorte = Recorte.de_agregado("meso", str(id_meso), rotulo, codes, nomes=nomes)
            code = recorte.sufixo
            nome = recorte.rotulo
            bbox = None
            self._log(self.tr("Mesoregion: {rotulo} — {count} municipalities").format(
                rotulo=recorte.rotulo, count=len(recorte.codes)), focar=True)
        elif modo == ModoRecorte.UF:
            uf = self.cmb_uf.currentData()
            if not uf:
                self._log(self.tr("Select a state."), focar=True)
                return
            if not gpkg or not ids:
                self._log(self.tr("Specify GeoPackage and at least 1 source."), focar=True)
                return
            nome_uf = divisao_regional.nome("uf", uf)
            rotulo = f"{nome_uf} ({uf})"
            munis = divisao_regional.municipios("uf", uf)
            codes = [c for c, _ in munis]
            nomes = [n for _, n in munis]
            recorte = Recorte.de_agregado("uf", str(uf).upper(), rotulo, codes, nomes=nomes)
            code = recorte.sufixo
            nome = recorte.rotulo
            bbox = None
            self._log(self.tr("State: {rotulo} — {count} municipalities").format(
                rotulo=recorte.rotulo, count=len(recorte.codes)), focar=True)
        elif modo == ModoRecorte.MACRO_SAUDE:
            id_macro = self.cmb_rm.currentData()
            if not id_macro:
                self._log(self.tr("Select a health macroregion."), focar=True)
                return
            if not gpkg or not ids:
                self._log(self.tr("Specify GeoPackage and at least 1 source."), focar=True)
                return
            uf = self.cmb_uf.currentData() or ""
            nome_macro = macro_saude.nome(id_macro) or str(id_macro)
            rotulo = f"Macrorregião de Saúde {nome_macro} ({uf})" if uf else f"Macrorregião de Saúde {nome_macro}"
            munis = macro_saude.municipios(id_macro)
            codes = [c for c, _ in munis]
            nomes = [n for _, n in munis]
            recorte = Recorte.de_agregado("macsaud", str(id_macro), rotulo, codes, nomes=nomes)
            code = recorte.sufixo
            nome = recorte.rotulo
            bbox = None
            self._log(self.tr("Health macroregion: {rotulo} — {count} municipalities").format(
                rotulo=recorte.rotulo, count=len(recorte.codes)), focar=True)
        elif modo == ModoRecorte.BRASIL:
            if not gpkg or not ids:
                self._log(self.tr("Specify GeoPackage and at least 1 source."), focar=True)
                return
            recorte = Recorte.de_pais()
            code = recorte.sufixo
            nome = "Brasil"
            bbox = None
            self._log(
                self.tr("Brazil — national download; large sources can take several minutes."),
                focar=True,
            )

        # Mesma normalização que `diagnostico.carregar_fontes` faz por
        # dentro — precisa acontecer aqui também porque `osm_vias` não passa
        # mais por `carregar_fontes`, e as duas trilhas têm de gravar no
        # MESMO arquivo .gpkg.
        if not gpkg.lower().endswith(".gpkg"):
            gpkg = gpkg + ".gpkg"
        # `osm_vias` roda como `OsmNetworkTask` (QgsTask, em segundo plano,
        # sem travar a UI) SOMENTE no modo município — nos demais recortes a
        # fonte segue no fluxo síncrono de `diagnostico.carregar_fontes`
        # (no modo RM, importação da base pré-processada do gisbr_base).
        osm_vias_selecionada = (modo == ModoRecorte.MUNICIPIO) and ("osm_vias" in ids)
        if osm_vias_selecionada:
            ids_sincronas = [sid for sid in ids if sid != "osm_vias"]
        else:
            ids_sincronas = ids
        censo_ano = None
        censo_datasets = ()
        if self.grp_censo.isChecked():
            if "geobr_setores" not in ids:
                self._log(
                    self.tr("Notice: the Census option only applies to census tracts ('geobr_setores').")
                )
            censo_ano = self.cmb_censo_ano.currentData()
            censo_datasets = tuple(self._get_checked_censo_datasets())
        mapbiomas_ano = None
        if "mapbiomas_cobertura" in ids:
            mapbiomas_ano = self.cmb_mapbiomas_ano.currentData()

        feedback = _LogFeedback(self.txt_log, progress_bar=self.progress_bar)
        self._feedback_atual = feedback
        self.btn_carregar.setEnabled(False)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.btn_cancelar.setEnabled(True)
        self.btn_cancelar.setVisible(True)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if ids_sincronas:
                res = diagnostico.carregar_fontes(
                    ids_sincronas, code_muni=code, nome_muni=nome, bbox=bbox, gpkg_path=gpkg,
                    add_basemap=self.chk_satelite.isChecked(),
                    force=self.chk_atualizar.isChecked(),
                    feedback=feedback,
                    recorte=recorte,
                    censo_ano=censo_ano, censo_datasets=censo_datasets,
                    mapbiomas_ano=mapbiomas_ano)
            else:
                res = {"ok": [], "falhou": [], "pulou": []}
        finally:
            QApplication.restoreOverrideCursor()
            self.btn_carregar.setEnabled(True)
            self._feedback_atual = None
            # Barra/botão só somem aqui quando NÃO houver OSM para rodar em
            # segundo plano — senão sumiriam com a task ainda no ar. Quando
            # há, ficam visíveis e só somem em `_on_osm_concluida`.
            if not osm_vias_selecionada:
                self.progress_bar.setVisible(False)
                self.btn_cancelar.setVisible(False)

        self._log(self.tr("OK: {layers}").format(layers=", ".join(res["ok"]) or "-"))
        for sid, msg in res["falhou"]:
            self._log(self.tr("FAILED {id}: {error}").format(id=sid, error=msg))
        for sid, msg in res["pulou"]:
            self._log(self.tr("SKIPPED {id}: {reason}").format(id=sid, reason=msg))

        if osm_vias_selecionada:
            self._iniciar_osm_vias(code, nome, gpkg, force=self.chk_atualizar.isChecked())

    def _iniciar_osm_vias(self, code, nome, gpkg, force):
        """Resolve o município na thread principal (`processing.run` e
        `QgsVectorLayer` não são seguros fora dela) e despacha
        `OsmNetworkTask` já com `bbox`/`mun_geom` prontos."""
        if self._task_osm is not None:
            # Guarda contra clique duplo em "Load selected": o botão volta a
            # ficar habilitado no `finally` do trecho síncrono antes da task
            # de OSM terminar. Sem esta checagem, despachar uma segunda task
            # aqui sobrescreveria `self._task_osm`, deixando a primeira
            # órfã (ninguém recebe `concluida`) e as duas gravando no MESMO
            # GeoPackage ao mesmo tempo.
            self._log(self.tr("SKIPPED osm_vias: a road network load is already in progress"))
            return

        municipio, bbox, mun_geom = osm_pipeline.resolve_municipio(code, nome)
        if municipio is None:
            self._log(self.tr("FAILED osm_vias: {error}").format(
                error=self.tr("could not resolve the municipality")), focar=True)
            self.progress_bar.setVisible(False)
            self.btn_cancelar.setVisible(False)
            return

        existentes = diagnostico._layers_existentes(gpkg)
        if (not force) and osm_pipeline.osm_vias_ja_existe(existentes, code):
            self._log(self.tr(
                "SKIPPED osm_vias: already in the GeoPackage (osm_links_{code}/osm_nodes_{code})"
            ).format(code=code))
            self.progress_bar.setVisible(False)
            self.btn_cancelar.setVisible(False)
            return

        self._log(self.tr("OSM: downloading road network in the background..."))
        self._osm_code, self._osm_nome, self._osm_gpkg = code, nome, gpkg
        cache_dir = os.path.dirname(gpkg) or "."

        task = OsmNetworkTask(
            self.tr("OSM road network - {code}").format(code=code),
            code, nome, bbox, mun_geom, cache_dir=cache_dir, force=force)
        task.mensagem.connect(self._log)
        task.progressChanged.connect(self._on_osm_progress)
        task.concluida.connect(self._on_osm_concluida)
        self._task_osm = task
        QgsApplication.taskManager().addTask(task)

    def _on_osm_progress(self, pct):
        self.progress_bar.setValue(int(pct))

    def _on_osm_concluida(self, dados):
        """Roda na thread principal (sinal `concluida` de `OsmNetworkTask`,
        emitido por `finished()`): monta as camadas, grava no GeoPackage,
        adiciona ao projeto e loga — o mesmo que o ramo `osm_vias` de
        `carregar_fontes` faz hoje no caminho síncrono."""
        self.progress_bar.setVisible(False)
        self.btn_cancelar.setVisible(False)
        task = self._task_osm
        self._task_osm = None
        code, nome, gpkg = self._osm_code, self._osm_nome, self._osm_gpkg

        if dados is None:
            if task is not None and task.isCanceled():
                self._log(self.tr("SKIPPED osm_vias: cancelled by the user"))
            elif task is not None and getattr(task, "sem_vias", False):
                # Paridade com o caminho síncrono de `carregar_fontes`:
                # "nenhuma via no bbox" é SKIPPED, não FAILED, não importa
                # qual trilha rodou.
                self._log(self.tr("SKIPPED osm_vias: {reason}").format(reason=task.erro))
            else:
                erro = getattr(task, "erro", None) if task is not None else None
                self._log(self.tr("FAILED osm_vias: {error}").format(
                    error=erro or self.tr("unknown error")), focar=True)
            return

        layers = osm_pipeline.montar_camadas(dados)
        osm_links = layers.get("osm_links")
        osm_nodes = layers.get("osm_nodes")
        osm_problemas = layers.get("osm_problemas")
        if osm_links is None or osm_nodes is None:
            metadata = dados.get("metadata", {})
            self._log(self.tr("FAILED osm_vias: {error}").format(
                error=metadata.get("erro") or self.tr("unknown error")), focar=True)
            return

        ok_links, _ = diagnostico._grava_gpkg(osm_links, gpkg, "osm_links_{}".format(code))
        ok_nodes, _ = diagnostico._grava_gpkg(osm_nodes, gpkg, "osm_nodes_{}".format(code))
        ok_problemas = True
        if osm_problemas is not None:
            ok_problemas, _ = diagnostico._grava_gpkg(osm_problemas, gpkg, "osm_problemas_{}".format(code))
        if not (ok_links and ok_nodes and ok_problemas):
            self._log(self.tr("FAILED osm_vias: {error}").format(
                error=self.tr("failed to write to the GeoPackage")), focar=True)
            return

        # Carregar DO GPKG, não da memory — mesma disciplina de `carregar_fontes`.
        osm_links_gpkg = QgsVectorLayer(
            "{}|layername=osm_links_{}".format(gpkg, code), "osm_links - {}".format(nome or code), "ogr")
        osm_nodes_gpkg = QgsVectorLayer(
            "{}|layername=osm_nodes_{}".format(gpkg, code), "osm_nodes - {}".format(nome or code), "ogr")
        if osm_links_gpkg.isValid():
            QgsProject.instance().addMapLayer(osm_links_gpkg)
            self._log("OK: osm_links (GPKG)")
        if osm_nodes_gpkg.isValid():
            QgsProject.instance().addMapLayer(osm_nodes_gpkg)
            self._log("OK: osm_nodes (GPKG)")
        if osm_problemas is not None:
            osm_problemas_gpkg = QgsVectorLayer(
                "{}|layername=osm_problemas_{}".format(gpkg, code), "osm_problemas - {}".format(nome or code), "ogr")
            if osm_problemas_gpkg.isValid():
                QgsProject.instance().addMapLayer(osm_problemas_gpkg)
                self._log("OK: osm_problemas (GPKG)")

    def _on_cancelar(self):
        if self._feedback_atual is not None:
            self._feedback_atual.cancel()
        if self._task_osm is not None:
            self._task_osm.cancel()
        self.btn_cancelar.setEnabled(False)
