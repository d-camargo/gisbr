# -*- coding: utf-8 -*-
"""read_parquet_fields: campos sem ler feicoes (Lote C5)."""
import pytest

pa = pytest.importorskip("pyarrow")
import pyarrow.parquet as pq

from gisbr.core import capabilities, loader_v2


def test_read_parquet_fields_pyarrow(tmp_path, monkeypatch):
    monkeypatch.setattr(capabilities, "parquet_backend", lambda: "pyarrow")
    f = tmp_path / "p.parquet"
    pq.write_table(pa.table({
        "abbrev_state": ["MG", "SP"], "code_muni": [1, 2],
        "geometry": pa.array([b"", b""], type=pa.binary()),
    }), str(f))
    campos = loader_v2.read_parquet_fields(f)
    assert campos.names() == ["abbrev_state", "code_muni"]
    assert campos.field("code_muni").isNumeric()


def test_pyarrow_igual_usa_filters_no_read_table(tmp_path, monkeypatch):
    f = tmp_path / "p.parquet"
    pq.write_table(pa.table({"uf": ["MG", "SP", "MG"], "cod": [1, 2, 3]}), str(f))
    vistos = {}
    original = pq.read_table

    def espia(*a, **k):
        vistos.update(k)
        return original(*a, **k)

    monkeypatch.setattr(pq, "read_table", espia)
    layer = loader_v2._load_with_pyarrow(f, "t", filtro=("cod", "3", "igual"))
    assert vistos["filters"] == [("cod", "==", 3)]
    assert layer.featureCount() == 1
