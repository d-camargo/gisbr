# -*- coding: utf-8 -*-
"""apply_code_filter nao pode devolver tudo quando o codigo nao e reconhecido (issue #2)."""
import pytest

from qgis.core import QgsVectorLayer, QgsFeature, QgsGeometry, QgsPointXY

from gisbr.core.loader import LoaderError, apply_code_filter


def _camada():
    layer = QgsVectorLayer(
        "Point?crs=EPSG:4674&field=code_muni:long&field=abbrev_state:string(2)",
        "t", "memory")
    pr = layer.dataProvider()
    feats = []
    for code, uf in ((3106200, "MG"), (3100100, "MG"), (3550308, "SP")):
        f = QgsFeature(layer.fields())
        f.setAttributes([code, uf])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
        feats.append(f)
    pr.addFeatures(feats)
    return layer


def _filtra(code, **kw):
    kw.setdefault("abbrev_column", "abbrev_state")
    return apply_code_filter(_camada(), code, "code_muni", **kw)


def test_xx_em_geografia_fatiada_levanta_erro(qgis_app):
    with pytest.raises(LoaderError):
        _filtra("XX", uf_sliced=True)


def test_codigo_numerico_invalido_fatiado_levanta_erro(qgis_app):
    with pytest.raises(LoaderError):
        _filtra("99", uf_sliced=True)


def test_coluna_inexistente_levanta_erro(qgis_app):
    layer = _camada()
    with pytest.raises(LoaderError):
        apply_code_filter(layer, "3106200", "coluna_que_nao_existe", uf_sliced=False)


def test_all_e_vazio_sem_filtro(qgis_app):
    for code in ("all", "ALL", "", None):
        assert _filtra(code, uf_sliced=True).featureCount() == 3


@pytest.mark.parametrize("code", ["MG", "mg", "31"])
def test_uf_valida_em_geografia_fatiada_nao_erra_nem_filtra(qgis_app, code):
    # o recorte por UF ja foi feito por narrow_by_uf; expr None e legitimo
    assert _filtra(code, uf_sliced=True).featureCount() == 3


def test_sete_digitos_filtra(qgis_app):
    assert _filtra("3106200", uf_sliced=True).featureCount() == 1


def test_sigla_inexistente_em_geografia_nacional_da_camada_vazia(qgis_app):
    # (c) com coluna de sigla o filtro roda e a camada fica vazia: sem erro
    assert _filtra("XX", uf_sliced=False).featureCount() == 0
