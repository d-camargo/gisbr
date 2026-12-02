# -*- coding: utf-8 -*-
"""Catalogo: download + parse do metadado v1.7.0 e selecao por geo/ano/simplificado.

Espelha select_metadata / select_year / select_simplified do geobr, mas usando
o modulo ``csv`` da stdlib (sem pandas).
"""

import csv
import io
import time
from pathlib import Path

from .constants import METADATA_URL
from .downloader import fetch, cache_dir

# Cache em memoria (por sessao) do metadado parseado.
_METADATA_CACHE = None

# Janela (s) em que um novo force_refresh e ignorado apos um bem-sucedido, e TTL
# (s) do cache negativo apos falha de rede.
_JANELA_REFRESH_S = 600
_TTL_FALHA_S = 300
_ULTIMO_REFRESH = None
_FALHA_EM = None
_FALHA_CLASSE = None


def _erro_falha_recente():
    """Excecao pronta se houve falha recente (cache negativo); senao None."""
    if _FALHA_EM is None:
        return None
    resta = _TTL_FALHA_S - (time.monotonic() - _FALHA_EM)
    if resta <= 0:
        return None
    msg = "catalogo indisponivel (falha recente; nova tentativa em {}s)".format(int(resta) + 1)
    try:
        return _FALHA_CLASSE(msg)
    except Exception:
        return RuntimeError(msg)


# Colunas esperadas no CSV v1.7.0.
_COLUMNS = ("geo", "year", "code", "download_path", "code_abbrev")


def _metadata_disk_path():
    return cache_dir() / "metadata_1.7.0_gpkg.csv"


def download_metadata(force_refresh=False, feedback=None):
    """Baixa (ou le do cache) o metadado e devolve lista de dicts.

    Cacheia em memoria por sessao e em disco. A coluna ``code_abbrev`` aparece
    no header real do CSV; tratamos tambem ``code_abrev`` por seguranca.
    """
    global _METADATA_CACHE, _ULTIMO_REFRESH, _FALHA_EM, _FALHA_CLASSE
    if (
        force_refresh
        and _METADATA_CACHE is not None
        and _ULTIMO_REFRESH is not None
        and time.monotonic() - _ULTIMO_REFRESH < _JANELA_REFRESH_S
    ):
        force_refresh = False
    if _METADATA_CACHE is not None and not force_refresh:
        return _METADATA_CACHE
    refresh_feito = False

    try:
        disk = _metadata_disk_path()
    except Exception:
        disk = None

    text = None
    if disk is not None and disk.exists() and disk.stat().st_size > 0 and not force_refresh:
        text = disk.read_text(encoding="utf-8")
    else:
        if force_refresh and disk is not None and disk.exists():
            try:
                disk.unlink()
            except OSError as exc:
                if feedback is not None:
                    from qgis.PyQt.QtCore import QCoreApplication
                    feedback.pushWarning(
                        QCoreApplication.translate(
                            "Catalog",
                            "Could not remove the cached metadata file {path}: {error}"
                        ).format(path=disk, error=exc)
                    )
        negativo = None if force_refresh else _erro_falha_recente()
        try:
            if negativo is not None:
                raise negativo
            path = fetch(METADATA_URL, feedback=feedback, force=force_refresh)
            text = path.read_text(encoding="utf-8")
            _FALHA_EM = None
            refresh_feito = force_refresh
        except Exception as exc:
            if negativo is None:
                _FALHA_EM = time.monotonic()
                _FALHA_CLASSE = type(exc)
            vendor_path = Path(__file__).parent / "data" / "metadata_1.7.0_gpkg.csv"
            if vendor_path.exists():
                text = vendor_path.read_text(encoding="utf-8")
                if feedback is not None:
                    from qgis.PyQt.QtCore import QCoreApplication
                    feedback.pushWarning(
                        QCoreApplication.translate(
                            "Catalog",
                            "Offline metadata copy used as fallback. Data might be outdated. (Error: {error})"
                        ).format(error=exc)
                    )
            else:
                raise exc

    rows = []
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        # normaliza chave de sigla (header pode variar)
        abbrev = row.get("code_abbrev", row.get("code_abrev", ""))
        rows.append(
            {
                "geo": (row.get("geo") or "").strip(),
                "year": (row.get("year") or "").strip(),
                "code": (row.get("code") or "").strip(),
                "download_path": (row.get("download_path") or "").strip(),
                "code_abbrev": (abbrev or "").strip(),
            }
        )
    _METADATA_CACHE = rows
    if refresh_feito:
        _ULTIMO_REFRESH = time.monotonic()
    return rows


def _rows_for_geo(geo, feedback=None):
    rows = [r for r in download_metadata(feedback=feedback) if r["geo"] == geo]
    if not rows:
        unique = sorted({r["geo"] for r in download_metadata(feedback=feedback)})
        raise ValueError(
            f"A geografia '{geo}' nao existe no metadado. "
            f"Disponiveis: {', '.join(unique)}"
        )
    return rows


def available_years(geo, feedback=None):
    """Anos disponiveis (ordenados) para uma geografia."""
    years = sorted({int(r["year"]) for r in _rows_for_geo(geo, feedback=feedback) if r["year"].isdigit()})
    return years


def select_year(geo, year=None, feedback=None):
    """Valida/escolhe o ano. Se ``year`` for None, usa o mais recente."""
    years = available_years(geo, feedback=feedback)
    if not years:
        raise ValueError(f"Nenhum ano disponivel para '{geo}'.")
    if year is None:
        return max(years)
    year = int(year)
    if year not in years:
        raise ValueError(
            f"Ano {year} indisponivel para '{geo}'. "
            f"Anos: {', '.join(map(str, years))}"
        )
    return year


def _is_simplified(row):
    return "simplified" in row["download_path"]


def select(geo, year=None, simplified=True, feedback=None):
    """Filtra o metadado por geo + ano + simplificado.

    Retorna lista de rows (dicts). Pode haver varias rows quando a geografia
    e fatiada por UF (ex.: municipality).
    """
    year = select_year(geo, year, feedback=feedback)
    base = [
        r
        for r in _rows_for_geo(geo, feedback=feedback)
        if r["year"].isdigit() and int(r["year"]) == year
    ]
    rows = [r for r in base if _is_simplified(r) == bool(simplified)]
    if not rows:
        # Geografias de pontos (escolas, sedes, saude...) muitas vezes nao tem
        # versao simplificada (ou vice-versa). Cai para a variante existente.
        rows = [r for r in base if _is_simplified(r) != bool(simplified)]
    if not rows:
        raise ValueError(
            f"Nenhum arquivo para geo='{geo}', ano={year}, "
            f"simplified={simplified}."
        )
    return rows


def narrow_by_uf(rows, uf_code, uf_abbrev):
    """Reduz as rows do metadado a uma UF (quando a geografia e fatiada).

    Espelha o filtro do geobr: ``str(code)[:2] in row['code']`` OU sigla em
    ``row['code_abbrev']``. Se nenhuma row casar (geografia nacional unica),
    devolve as rows originais inalteradas.
    """
    if uf_code is None:
        return rows
    prefix = str(uf_code)
    matched = [
        r
        for r in rows
        if prefix in str(r["code"]) or (uf_abbrev and uf_abbrev == r["code_abbrev"])
    ]
    return matched if matched else rows
