# -*- coding: utf-8 -*-
"""Download com cache em disco e cadeia de mirrors (IPEA -> GitHub).

100% API nativa: QgsBlockingNetworkRequest + QNetworkRequest + stdlib.
Sem requests / urllib de terceiros.
"""

import json
from pathlib import Path

from qgis.PyQt.QtCore import QStandardPaths, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest
from qgis.core import QgsBlockingNetworkRequest

from .constants import CACHE_SUBDIR, GITHUB_MIRRORS, IPEA_V2_FALLBACK_BASE
from .ssl_support import configure_request, last_errors


class DownloadError(Exception):
    """Falha ao baixar um recurso de todos os mirrors."""


def cache_dir():
    """Diretorio de cache em disco: ~/.cache/geobr-qgis/ (ou equivalente)."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
    # CacheLocation ja inclui o nome da app no QGIS; ainda assim isolamos.
    path = Path(base) / CACHE_SUBDIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def _mirror_urls(url):
    """Dada uma URL primaria, devolve [primaria, *mirrors] usando o file_id."""
    file_id = url.rstrip("/").split("/")[-1]
    return [url] + [mirror.rstrip("/") + "/" + file_id for mirror in GITHUB_MIRRORS]


def _http_get(url):
    """GET sincrono via QgsBlockingNetworkRequest. Retorna bytes ou levanta."""
    request = QNetworkRequest(QUrl(url))
    # Alguns servidores (IPEA) filtram por User-Agent vazio.
    request.setHeader(
        QNetworkRequest.KnownHeaders.UserAgentHeader,
        "geobr-qgis/0.1 (+https://github.com/d-camargo/geobr-qgis)",
    )
    configure_request(request)
    blocking = QgsBlockingNetworkRequest()
    err = blocking.get(request, forceRefresh=True)
    reply = blocking.reply()
    host = QUrl(url).host()
    if err != QgsBlockingNetworkRequest.ErrorCode.NoError:
        err_msg = blocking.errorMessage()
        if reply:
            err_msg = err_msg or reply.errorString()
        raise DownloadError(f"erro de rede em {url} (host: {host}): {err_msg or err}")
    if reply:
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if status is not None and int(status) >= 400:
            raise DownloadError(f"HTTP {status} em {url} (host: {host})")
    data = bytes(reply.content()) if reply else b""
    if not data:
        raise DownloadError(f"resposta vazia em {url} (host: {host})")
    return data


def _format_friendly_error(errors, file_id=None):
    """Gera uma mensagem de erro amigável em português explicando as causas prováveis."""
    details = "\n".join(errors)
    target = f" '{file_id}'" if file_id else ""
    ssl_errs = last_errors()
    ssl_info = "O plugin embarca certificados de CA próprios (em core/certs/)."
    if ssl_errs:
        ssl_info += "\n  Falhas registradas no carregamento de certificados:\n" + "\n".join(f"  - {e}" for e in ssl_errs)

    return (
        f"Não foi possível concluir o download{target} de nenhuma das fontes/mirrors disponíveis.\n\n"
        f"Status de SSL: {ssl_info}\n\n"
        "Causas prováveis:\n"
        "1. Certificado intermediário SSL ausente ou desatualizado no QGIS/sistema (ex.: cadeia incompleta do servidor IPEA).\n"
        "2. Antivírus, firewall ou proxy corporativo interceptando a conexão HTTPS (inspeção de tráfego SSL/TLS - MITM).\n"
        "3. Falta de conexão com a internet ou indisponibilidade temporária nos servidores do IPEA/GitHub.\n\n"
        "Recomendações:\n"
        "- Se estiver em rede corporativa, verifique se há bloqueios a conexões seguras externas.\n"
        "- O plugin tenta usar cópias locais/cache quando aplicável, mas o download inicial exige uma conexão funcional.\n\n"
        f"Detalhes técnicos dos erros:\n{details}"
    )


def fetch_bytes(url, usar_mirrors=True):
    """Baixa um recurso tentando IPEA -> mirrors. Retorna bytes.

    ``usar_mirrors=False`` tenta so a URL dada (ex.: URL de API, sem espelho).

    Nao usa cache (para metadados pequenos que cacheamos em memoria/CSV).
    """
    errors = []
    candidatos = _mirror_urls(url) if usar_mirrors else [url]
    for candidate in candidatos:
        try:
            return _http_get(candidate)
        except DownloadError as exc:  # tenta proximo mirror
            errors.append(f"  - {candidate}: {exc}")
    raise DownloadError(_format_friendly_error(errors))


_HTML_PREFIXOS = (b"<!doctype html", b"<html")
_SQLITE_MAGIC = b"SQLite format 3\x00"


def _parece_html(cabeca):
    texto = cabeca.lstrip(b"\xef\xbb\xbf \t\r\n\x0b\x0c").lower()
    return texto.startswith(_HTML_PREFIXOS)


def _assinatura_cabeca_cauda(file_id, cabeca, cauda, inteiro=None):
    """Nucleo da validacao. ``inteiro`` so e necessario para .json/.geojson."""
    ext = Path(file_id).suffix.lower()
    if ext == ".gpkg":
        return cabeca.startswith(_SQLITE_MAGIC)
    if ext == ".parquet":
        return cabeca.startswith(b"PAR1") and cauda.endswith(b"PAR1")
    if ext == ".zip":
        return cabeca.startswith(b"PK\x03\x04") or cabeca.startswith(b"PK\x05\x06")
    if _parece_html(cabeca):
        return False
    if ext in (".json", ".geojson"):
        try:
            json.loads(inteiro.decode("utf-8-sig"))
        except Exception:
            return False
    return True


def _assinatura_ok(file_id, data):
    """True se ``data`` (bytes) tem cara do tipo indicado pela extensao de file_id."""
    return _assinatura_cabeca_cauda(file_id, data[:64], data[-4:], inteiro=data)


def _assinatura_ok_arquivo(path):
    """Como _assinatura_ok, lendo so cabeca/cauda (exceto json, que e pequeno)."""
    path = Path(path)
    try:
        if path.suffix.lower() in (".json", ".geojson"):
            return _assinatura_ok(path.name, path.read_bytes())
        with open(path, "rb") as fh:
            cabeca = fh.read(64)
            tamanho = path.stat().st_size
            fh.seek(max(tamanho - 4, 0))
            cauda = fh.read(4)
        return _assinatura_cabeca_cauda(path.name, cabeca, cauda)
    except OSError:
        return False


def _fetch_to_cache(file_id, urls, feedback=None, force=False):
    """Baixa um arquivo para o cache tentando ``urls`` em ordem. Retorna Path.

    ``force=True`` ignora o cache; se todos os candidatos falharem e houver
    copia valida, mantem a copia (com aviso) em vez de levantar.
    """
    dest = cache_dir() / file_id
    copia_valida = False

    if dest.exists() and dest.stat().st_size > 0:
        if _assinatura_ok_arquivo(dest):
            copia_valida = True
            if not force:
                if feedback is not None:
                    feedback.pushInfo(f"[cache] {file_id}")
                return dest
        else:
            if feedback is not None:
                feedback.pushInfo(f"[cache] {file_id} invalido (assinatura); baixando de novo")
            try:
                dest.unlink()
            except OSError:
                pass

    if feedback is not None:
        feedback.pushInfo(f"[download] {file_id}")

    errors = []
    for candidate in urls:
        try:
            data = _http_get(candidate)
        except DownloadError as exc:
            errors.append(f"  - {candidate}: {exc}")
            continue
        if not data:
            errors.append(f"  - {candidate}: arquivo vazio")
            continue
        if not _assinatura_ok(file_id, data):
            ext = Path(file_id).suffix.lower() or file_id
            errors.append(
                f"  - {candidate}: conteudo invalido (assinatura nao confere com {ext})"
            )
            continue
        tmp = dest.with_suffix(dest.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(dest)
        return dest

    if force and copia_valida and dest.exists():
        if feedback is not None:
            feedback.pushWarning(
                f"Nao foi possivel atualizar {file_id}; mantida a copia em cache."
            )
        return dest

    raise DownloadError(_format_friendly_error(errors, file_id))


def fetch(url, feedback=None, force=False):
    """Baixa um arquivo do backend v1.7.0 (GPKG) para o cache. Retorna Path.

    Cadeia ``url_solver`` do geobr: IPEA primario -> mirror GitHub (mesmo
    file_id).
    """
    file_id = url.rstrip("/").split("/")[-1]
    return _fetch_to_cache(file_id, _mirror_urls(url), feedback=feedback, force=force)


def fetch_v2(file_name, download_url, feedback=None, force=False):
    """Baixa um arquivo .parquet do backend v2 para o cache. Retorna Path.

    Cadeia INVERTIDA em relacao ao v1.7.0: GitHub (asset) primario -> IPEA
    fallback (``data_v2.0.0/<file_name>``).
    """
    urls = [download_url, f"{IPEA_V2_FALLBACK_BASE}/{file_name}"]
    return _fetch_to_cache(file_name, urls, feedback=feedback, force=force)


def fetch_asset(file_name, url, feedback=None, force=False):
    """Baixa um asset por URL unica para o cache (ex.: parquet do censobr)."""
    return _fetch_to_cache(file_name, [url], feedback=feedback, force=force)
