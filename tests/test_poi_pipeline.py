# -*- coding: utf-8 -*-
"""Testes para gisbr.core.poi_pipeline (_montar_camadas e integracao com QGIS)."""

import pytest

qgis_core = pytest.importorskip("qgis.core")
from qgis.core import QgsGeometry, QgsPointXY

from gisbr.core.poi_parser import AREA_M2_TO_FT2
from gisbr.core.poi_pipeline import _montar_camadas


def test_montar_camadas_sintetico(qgis_app):
    # Municipio: quadrado simples em graus (-44.0 a -43.0 lon, -20.0 a -19.0 lat)
    mun_polygon = [
        QgsPointXY(-44.0, -20.0),
        QgsPointXY(-44.0, -19.0),
        QgsPointXY(-43.0, -19.0),
        QgsPointXY(-43.0, -20.0),
        QgsPointXY(-44.0, -20.0),
    ]
    mun_geom = QgsGeometry.fromPolygonXY([mun_polygon])

    registros = [
        # (a) node dentro
        {
            "poi_id": 1,
            "osm_type": "node",
            "osm_id": 101,
            "name": "Node Dentro",
            "building": "",
            "amenity": "cafe",
            "way": "",
            "poi_type": "cafe",
            "aneis": [],
            "lon": -43.5,
            "lat": -19.5,
        },
        # (b) node fora
        {
            "poi_id": 2,
            "osm_type": "node",
            "osm_id": 102,
            "name": "Node Fora",
            "building": "",
            "amenity": "restaurant",
            "way": "",
            "poi_type": "restaurant",
            "aneis": [],
            "lon": -42.5,
            "lat": -19.5,
        },
        # (c) way de anel unico dentro
        {
            "poi_id": 3,
            "osm_type": "way",
            "osm_id": 201,
            "name": "Way Anel Unico Dentro",
            "building": "yes",
            "amenity": "",
            "way": "",
            "poi_type": "yes",
            "aneis": [
                [
                    (-43.6, -19.6),
                    (-43.6, -19.4),
                    (-43.4, -19.4),
                    (-43.4, -19.6),
                    (-43.6, -19.6),
                ]
            ],
            "lon": None,
            "lat": None,
        },
        # (d) relacao multi-anel dentro (outer + inner)
        {
            "poi_id": 4,
            "osm_type": "relation",
            "osm_id": 301,
            "name": "Relacao Multi-Anel Dentro",
            "building": "yes",
            "amenity": "school",
            "way": "",
            "poi_type": "school",
            "aneis": [
                [
                    (-43.8, -19.8),
                    (-43.8, -19.2),
                    (-43.2, -19.2),
                    (-43.2, -19.8),
                    (-43.8, -19.8),
                ],
                [
                    (-43.6, -19.6),
                    (-43.6, -19.4),
                    (-43.4, -19.4),
                    (-43.4, -19.6),
                    (-43.6, -19.6),
                ],
            ],
            "lon": None,
            "lat": None,
        },
        # (e) way cujo centroide cai fora
        {
            "poi_id": 5,
            "osm_type": "way",
            "osm_id": 202,
            "name": "Way Centroid Fora",
            "building": "yes",
            "amenity": "",
            "way": "",
            "poi_type": "yes",
            "aneis": [
                [
                    (-42.6, -19.6),
                    (-42.6, -19.4),
                    (-42.4, -19.4),
                    (-42.4, -19.6),
                    (-42.6, -19.6),
                ]
            ],
            "lon": None,
            "lat": None,
        },
    ]

    # Nenhuma excecao deve ser lancada (teste de regressao do TypeError)
    pois_layer, area_layer, por_tipo, building_yes = _montar_camadas(registros, mun_geom)

    # Assercoes de contagem e por_tipo
    assert pois_layer.featureCount() == 3
    assert area_layer.featureCount() == 2
    assert por_tipo == {"node": 1, "way": 1, "relation": 1}

    # Assercoes na camada de pontos
    features_pois = list(pois_layer.getFeatures())
    feats_by_poi_id = {f["poi_id"]: f for f in features_pois}
    assert set(feats_by_poi_id.keys()) == {1, 3, 4}

    # Node (a)
    feat_node = feats_by_poi_id[1]
    assert feat_node["osm_type"] == "node"
    assert feat_node["area"] == 0.0
    assert feat_node["area_ft2"] == 0.0
    assert feat_node["centroid_lon"] == pytest.approx(-43.5)
    assert feat_node["centroid_lat"] == pytest.approx(-19.5)
    pt_node = feat_node.geometry().asPoint()
    assert pt_node.x() == pytest.approx(feat_node["centroid_lon"])
    assert pt_node.y() == pytest.approx(feat_node["centroid_lat"])

    # Poligonos (c) e (d)
    features_area = list(area_layer.getFeatures())
    area_feats_by_poi_id = {f["poi_id"]: f for f in features_area}
    assert set(area_feats_by_poi_id.keys()) == {3, 4}

    for poi_id in (3, 4):
        f_poi = feats_by_poi_id[poi_id]
        f_area = area_feats_by_poi_id[poi_id]

        assert f_poi["area"] > 0.0
        assert f_poi["area_ft2"] == pytest.approx(f_poi["area"] * AREA_M2_TO_FT2)
        assert f_area["area"] == f_poi["area"]
        assert f_area["area_ft2"] == f_poi["area_ft2"]

        pt = f_poi.geometry().asPoint()
        assert pt.x() == pytest.approx(f_poi["centroid_lon"])
        assert pt.y() == pytest.approx(f_poi["centroid_lat"])


def test_camada_de_area_e_multipolygon(qgis_app):
    """A camada de footprints recebe MultiPolygon (relation) e Polygon: tipo da camada = MultiPolygon."""
    from qgis.core import QgsWkbTypes

    mun = QgsGeometry.fromPolygonXY([[QgsPointXY(-44, -20), QgsPointXY(-44, -19),
                                      QgsPointXY(-43, -19), QgsPointXY(-43, -20),
                                      QgsPointXY(-44, -20)]])
    anel = [(-43.6, -19.6), (-43.6, -19.4), (-43.4, -19.4), (-43.4, -19.6), (-43.6, -19.6)]
    buraco = [(-43.55, -19.55), (-43.55, -19.45), (-43.45, -19.45), (-43.45, -19.55),
              (-43.55, -19.55)]
    reg = {"poi_id": 1, "osm_type": "relation", "osm_id": 1, "name": "", "building": "yes",
           "amenity": "", "way": "", "poi_type": "yes", "aneis": [anel, buraco],
           "lon": None, "lat": None}
    _pois, area_layer, _t, _b = _montar_camadas([reg], mun)
    assert QgsWkbTypes.isMultiType(area_layer.wkbType())
    assert area_layer.featureCount() == 1


def _quad(x, y, s):
    return [(x, y), (x, y + s), (x + s, y + s), (x + s, y), (x, y)]


def _reg_poligonos(poligonos):
    return {"poi_id": 1, "osm_type": "relation", "osm_id": 1, "name": "", "building": "yes",
            "amenity": "", "way": "", "poi_type": "yes",
            "aneis": [p[0] for p in poligonos], "poligonos": poligonos,
            "lon": None, "lat": None}


_MUN = None


def _mun():
    return QgsGeometry.fromPolygonXY([[QgsPointXY(-44, -20), QgsPointXY(-44, -19),
                                       QgsPointXY(-43, -19), QgsPointXY(-43, -20),
                                       QgsPointXY(-44, -20)]])


def test_area_de_outer_com_inner_subtrai_o_furo(qgis_app):
    k = 0.0009  # ~100 m
    reg = _reg_poligonos([[_quad(-43.5, -19.5, k), _quad(-43.5 + k / 4, -19.5 + k / 4, k / 2)]])
    _pois, area_layer, _t, _b = _montar_camadas([reg], _mun())
    f = next(area_layer.getFeatures())
    # relativo ao outer sem furo medido pelo mesmo medidor
    reg2 = _reg_poligonos([[_quad(-43.5, -19.5, k)]])
    _p, al2, _t, _b = _montar_camadas([reg2], _mun())
    f2 = next(al2.getFeatures())
    assert f["area"] == pytest.approx(f2["area"] * 0.75, rel=0.01)
    assert len(f.geometry().asMultiPolygon()[0]) == 2  # exterior + 1 furo


def test_dois_outers_disjuntos_somam_areas_sem_furo(qgis_app):
    k = 0.0009
    reg = _reg_poligonos([[_quad(-43.5, -19.5, k)], [_quad(-43.3, -19.3, k)]])
    _p, area_layer, _t, _b = _montar_camadas([reg], _mun())
    f = next(area_layer.getFeatures())
    um = QgsGeometry.fromPolygonXY([[QgsPointXY(x, y) for x, y in _quad(-43.5, -19.5, k)]])
    from gisbr.core.poi_pipeline import _medidor_area
    esperado = 2 * _medidor_area().measureArea(um)
    assert f["area"] == pytest.approx(esperado, rel=0.01)
    partes = f.geometry().asMultiPolygon()
    assert len(partes) == 2
    assert all(len(p) == 1 for p in partes)
