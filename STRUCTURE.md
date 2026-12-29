# Estrutura do repositório

O plugin vive na subpasta `gisbr/` (`plugin_path` no `.qgis-plugin-ci`), e só ela entra no zip publicado. O resto da raiz é material de projeto, testes e documentação.

## `gisbr/` (vai no pacote)

- `__init__.py`, `geobr_qgis_plugin.py`, `provider.py`: entrada do plugin, painel e provider do Processing.
- `metadata.txt`: metadados lidos pelo QGIS e pelo plugins.qgis.org; o bloco `changelog` gera o `CHANGELOG.md`.
- `algorithms/`: os 57 algoritmos (`read_*`, `read_*_v2`, `join_censo`) e, em `diagnostico/`, `osm_network` e `export_poi_gmns`.
- `core/`: catálogos, download, cache e leitura do geobr/censobr; `sources.py` (catálogo de fontes), `recorte.py` e `diagnostico.py` (motor do painel); pipelines de OSM, POIs, redes oficiais e agropecuária.
- `core/connectors/`: um conector por protocolo.
- `core/data/`: tabelas embarcadas (divisão regional, RMs, macrorregiões de saúde, legenda do MapBiomas).
- `core/certs/`: certificados embarcados.
- `gui/`: painel do diagnóstico.
- `i18n/`: tradução PT-BR.

## Raiz (fora do pacote)

- `docs/` e `mkdocs.yml`: site https://gisbr.dcamargo.com.br, publicado pelo GitHub Actions. `docs/diagnostico-plano-diretor/` é pesquisa interna e não vai para o site.
- `tests/`: suíte de testes.
- `tools/`: geradores do site e das tabelas embarcadas, e verificações do pacote e do TLS das fontes.
- `desafio-2-port/`: código portado de projeto anterior, não integrado.
- `OSM_ARQUITETURA.md`: notas de desenho do motor OSM.
- `Makefile`: `make deploy`, `make test`, `make docs`, `make package`.
