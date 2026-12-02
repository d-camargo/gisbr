# -*- coding: utf-8 -*-
"""Validade (TTL) do cache do Overpass em `compute_osm_network` (Lote C2)."""
import os
import time

import pytest

pytestmark = pytest.mark.usefixtures("qgis_app")

PAYLOAD = {
    "elements": [
        {"type": "node", "id": 1, "lat": -19.95, "lon": -43.95},
        {"type": "node", "id": 2, "lat": -19.95, "lon": -43.94},
        {"type": "way", "id": 100, "nodes": [1, 2], "tags": {"highway": "residential"}},
    ]
}


class _Fb:
    def __init__(self):
        self.msgs = []

    def pushInfo(self, m):
        self.msgs.append(m)

    def isCanceled(self):
        return False

    def setProgress(self, p):
        pass

    def setProgressText(self, t):
        pass


def _prepara(tmp_path, dias, qgis_app):
    if qgis_app is None:
        pytest.skip("QGIS indisponivel neste ambiente")
    from gisbr.core import osm_pipeline
    from gisbr.core.connectors import osm

    cache = tmp_path / "osm_overpass_3106200.json"
    osm.save_overpass_cache(PAYLOAD, cache)
    antigo = time.time() - dias * 86400
    os.utime(cache, (antigo, antigo))
    return osm_pipeline, osm


def _roda(osm_pipeline, tmp_path, fb):
    return osm_pipeline.compute_osm_network(
        "3106200", "BH", (-44, -20, -43.9, -19.9), None, cache_dir=tmp_path, feedback=fb)


def test_constante_ttl():
    from gisbr.core import osm_pipeline
    assert osm_pipeline.OVERPASS_CACHE_TTL_DIAS == 30


def test_cache_novo_reutiliza_sem_consultar(qgis_app, monkeypatch, tmp_path):
    osm_pipeline, osm = _prepara(tmp_path, 1, qgis_app)
    chamadas = []
    monkeypatch.setattr(osm, "fetch_overpass_json", lambda *a, **k: chamadas.append(1) or PAYLOAD)
    fb = _Fb()
    _roda(osm_pipeline, tmp_path, fb)
    assert chamadas == []
    assert any("cache reutilizado" in m for m in fb.msgs)


def test_cache_de_31_dias_consulta(qgis_app, monkeypatch, tmp_path):
    osm_pipeline, osm = _prepara(tmp_path, 31, qgis_app)
    chamadas = []
    monkeypatch.setattr(osm, "fetch_overpass_json", lambda *a, **k: chamadas.append(1) or PAYLOAD)
    fb = _Fb()
    _roda(osm_pipeline, tmp_path, fb)
    assert chamadas == [1]
    assert any("cache expirado (31 dias), consultando Overpass" in m for m in fb.msgs)


def test_cache_expirado_com_overpass_falhando_usa_expirado(qgis_app, monkeypatch, tmp_path):
    osm_pipeline, osm = _prepara(tmp_path, 31, qgis_app)

    def falha(*a, **k):
        raise osm.OverpassError("fora do ar")

    monkeypatch.setattr(osm, "fetch_overpass_json", falha)
    fb = _Fb()
    dados = _roda(osm_pipeline, tmp_path, fb)
    assert any("Overpass falhou; usando cache expirado de 31 dias" in m for m in fb.msgs)
    assert "erro" not in dados["metadata"] or "Overpass" not in str(dados["metadata"].get("erro"))


def test_force_ignora_cache(qgis_app, monkeypatch, tmp_path):
    osm_pipeline, osm = _prepara(tmp_path, 1, qgis_app)
    chamadas = []
    monkeypatch.setattr(osm, "fetch_overpass_json", lambda *a, **k: chamadas.append(1) or PAYLOAD)
    osm_pipeline.compute_osm_network(
        "3106200", "BH", (-44, -20, -43.9, -19.9), None, cache_dir=tmp_path, force=True)
    assert chamadas == [1]


def test_force_com_overpass_falhando_usa_cache_existente(qgis_app, monkeypatch, tmp_path):
    osm_pipeline, osm = _prepara(tmp_path, 2, qgis_app)

    def falha(*a, **k):
        raise osm.OverpassError("fora do ar")

    monkeypatch.setattr(osm, "fetch_overpass_json", falha)
    fb = _Fb()
    osm_pipeline.compute_osm_network(
        "3106200", "BH", (-44, -20, -43.9, -19.9), None, cache_dir=tmp_path, force=True, feedback=fb)
    assert any("Overpass falhou; usando cache de 2 dias" in m for m in fb.msgs)
