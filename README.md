# GISBR

**English** | [Português](#português) | [Documentation](https://gisbr.dcamargo.com.br)

GISBR brings official Brazilian spatial data **into QGIS**, using **only PyQGIS and the Python stdlib** (with one optional exception for Parquet). It does two things:

1. **Master Plan Diagnostic** — a dock panel that, given a municipality (or a larger extent, up to the whole country), loads the official layers needed to draft or review a *Plano Diretor*: 75 sources in 9 thematic axes.
2. **geobr / censobr mirror** — "1-line → 1-layer" access to the datasets of the [**geobr**](https://github.com/ipeaGIT/geobr) and [**censobr**](https://github.com/ipeaGIT/censobr) (IPEA) packages, as Processing algorithms.

All data is output in **SIRGAS 2000 / EPSG:4674**.

## Installation

In QGIS, go to **Plugins → Manage and Install Plugins**, search for "GISBR" and install it. QGIS will notify you when a new version is out. See [Requirements](#requirements) for supported versions.

## Master Plan Diagnostic

Open the **GISBR** panel (toolbar button / *Plugins → GISBR*), choose the extent, tick the sources you want (checkboxes grouped by axis), pick a destination **GeoPackage** and click **Load**. GISBR downloads each source filtered to that extent, clips it to the corresponding polygon, saves one layer per source in the GeoPackage, and adds them to the project.

| Extent | What it covers | Layer suffix |
|---|---|---|
| **Municipality** | One municipality | `_<code>` |
| **Microregion** / **Mesoregion** | IBGE regional division | `_micro<id>` / `_meso<id>` |
| **Metropolitan region** | One of the 84 RMs cataloged by IBGE | `_rm<id>` |
| **State** | One state | `_uf<abbr>` |
| **Health macroregion** | One of the 121 macroregions of the Ministry of Health | `_macsaud<id>` |
| **Brazil** | 23 national sources, country-wide and without clipping | `_paisbr` |

In the multi-municipality extents a boundary layer (`rm_<id>`, `micro_<id>`, …) is saved alongside, except for Brazil. Heavy sources are disabled at the larger scales, and state-level sources only appear inside their own state (MG, GO, DF, RS, PR and SP).

- **75 sources** across **9 axes**: Transport · Drainage & Sanitation · Demography · Environment · Education · Health · Urban · Administrative · Agriculture & Livestock. They come from federal agencies (IBGE, DNIT, ANA, SGB/CPRM, ANM, INCRA and others), from state geoservices, from MapBiomas and from OpenStreetMap. Full list: [data sources](https://gisbr.dcamargo.com.br/en/referencia/fontes/).
- **Connectors** (one per protocol): **WFS**, **ArcGIS REST**, **OSM/Overpass**, **IBGE Agregados v3** (tabular data), **remote ZIP**, **Cloud Optimized GeoTIFF** (MapBiomas), **local file** (for data behind a gov.br login), **geobr** (v1/v2), and an optional **Esri World Imagery** satellite basemap.
- **Routable official networks**: DNIT, state highway (MG, PR, GO, SP) and railway layers are built as networks (links, nodes, problems and removed segments), with geometry fixes, planned segments left out and federal highways de-duplicated from the state layers.
- **OSM road network engine**: the `osm_vias` source (Transport axis) builds the road network from the real OpenStreetMap topology — ways split into arcs at shared node IDs, vehicle and pedestrian networks kept separate — with a connectivity-check layer (islands, dangling ends, one-way traps, node-less crossings) and the `gisbr:osm_network` Processing algorithm for other plugins to reuse the same network. It runs by municipality through Overpass, or by metropolitan region from a pre-built vehicle network ([gisbr_base](https://github.com/d-camargo/gisbr_base)) covering the 84 RMs.
- **OSM Points of Interest engine**: the `osm_pois` source (Urban axis) downloads buildings, amenities and station-like POIs via Overpass for the selected municipality — same POI predicate as osm2gmns — writing `osm_pois_<code>` (points) and `osm_pois_area_<code>` (footprints) layers with areas in m²/ft²; the `gisbr:export_poi_gmns` algorithm exports them as a grid2demand-ready `poi.csv`. See the guide at [gisbr.dcamargo.com.br](https://gisbr.dcamargo.com.br). POIs are available by municipality only.
- **Server-side filter** by municipality when the service supports it, plus a **client-side clip to the municipality polygon** (avoids pulling neighbors). Empty layers are skipped; already-downloaded layers are skipped unless you tick *Update already-downloaded layers*.

## geobr / censobr mirror

The plugin also acts as a QGIS **Processing Provider** (`gisbr`) with **57 algorithms**:

- **Phase 1 (GeoPackage legacy v1.7.0)** — 26 `read_*` algorithms: `read_country`, `read_state`, `read_municipality`, `read_census_tract`, `read_biomes`, `read_amazon`, `read_health_facilities`, `read_schools`, etc.
- **Phase 2 (Parquet v2.0.0 + censobr)** — 28 `read_*_v2` algorithms (loaded via the GDAL Parquet driver or an optional `pyarrow` fallback), plus v2-only geographies (`read_favela_v2`, `read_polling_places_v2`, `read_quilombola_land_v2`).
- **Integration & diagnostic** — `join_censo` joins geobr census tracts with censobr demographic tables using `code_tract`; `export_poi_gmns` exports the OSM POI layers as a grid2demand-ready `poi.csv`; `osm_network` builds the same municipal road network topology (links/nodes/connectivity) as the diagnostic panel, for other plugins to consume via `processing.run()`.

Each `read_*` algorithm parses the official IPEA metadata catalog, selects the right URL by `geo`/`year`/`simplified`, downloads to a local disk cache with a **mirror fallback chain** (IPEA primary → GitHub mirror), and loads the result as a QGIS vector layer, filtered by code/state.

### Common parameters

| Param | Type | Note |
|---|---|---|
| `YEAR` | enum | Populated from the catalog; default is the most recent year. |
| `CODE` | string | `"all"`, state abbreviation (`"MG"`), or IBGE code (`31`, `3106200`). |
| `SIMPLIFIED` | bool | Default `True` for faster rendering. |
| `OUTPUT` | sink | Output layer. |

> Geographies split by state (e.g., `municipality`, `census_tract`) download **only that state** when `CODE` is provided, avoiding a full-country download.

## Language

The UI follows the **QGIS locale**: Portuguese (pt) shows the **PT-BR** translation; any other locale shows **English** (the source language). Change it in *Settings → Options → General → Override system locale* and restart QGIS. There is no in-plugin language button.

## Data vintage (reference year)

Distinguish the **reference year of the data** (vintage) from the **extraction date** (when the download happened):

- **geobr**: Phase 1 references IBGE data up to ~2020; Phase 2 up to 2022/2025.
- **Diagnostic**: each source has its own reference year (e.g., DNIT SNV comes from the current edition, currently `202610A`). See [docs/diagnostico-plano-diretor/fontes-detalhe.md](docs/diagnostico-plano-diretor/fontes-detalhe.md).

Downloaded layers store the download date in a custom property `data_extracao`, distinct from the dataset's vintage.

## SIGEF / INCRA bases

The SIGEF certified parcels have no public endpoint: the INCRA export service (`https://certificacao.incra.gov.br/csv_shp/export_shp.py`) answers with a gov.br login page, and no official mirror (INDE, geoservicos.incra.gov.br, dados.gov.br) publishes them anonymously (measured on 2026-08-23, see [docs/diagnostico-plano-diretor/incra-sigef-acesso.md](docs/diagnostico-plano-diretor/incra-sigef-acesso.md)). GISBR therefore never asks for and never stores credentials. Workflow:

1. Logged in with your own gov.br account, download the certified parcels Shapefile from the INCRA export service;
2. Point the "Manual downloads folder" field of the diagnostic panel to that folder (it defaults to the system Downloads folder);
3. Check the "INCRA/SIGEF" source (8. Administrative axis) — GISBR picks the newest matching file in that folder, clips it to the municipality polygon and saves it to the GeoPackage like any other source. If the file is missing, the source is skipped with a note telling you where to get it.

## Requirements

- QGIS **3.16+** and **QGIS 4.x (Qt6)** — the plugin declares `supportsQt6=True` and is tested against both Qt5 and Qt6 builds.
- Internet connection for the first download (subsequent uses are cached).
- **For Parquet (Phase 2 and the v2-only diagnostic sources)**: QGIS with GDAL Parquet support, or `pyarrow` installed as an optional fallback.

## Network robustness

- **Bundled certificates**: the plugin ships the CA trust anchors for the servers it talks to and injects them **additively** on top of the system trust store (it never relaxes certificate verification). The injection goes into the QGIS process-wide default TLS configuration, so it also reaches the XYZ basemap and other plugins; details in [docs/ssl-ipea-windows.md](docs/ssl-ipea-windows.md). This is what fixes the "unable to find issuer certificate" error on a freshly installed Windows/OSGeo4W, where the OpenSSL stack used by QGIS doesn't pull root/intermediate certificates from the Windows certificate store the way a browser does.
- **Truncation warnings**: when a service cuts off the response short of the full result (WFS `numberMatched`, ArcGIS `maxRecordCount`), the log shows a warning and the resulting layer carries a `truncado` custom property, instead of silently loading a partial dataset.
- **Errors reported over HTTP 200**: ArcGIS REST and WFS servers can answer `200 OK` with an error body instead of failing at the HTTP level. The connectors inspect that body and surface the server's own code and message, instead of a generic "failed to open the layer".

## Installation (development)

```bash
cd ~/Documents/GIS/gisbr/   # or where the repository is located
make deploy        # symlinks to profiles/default/python/plugins/gisbr
make test          # syntax check only (ast.parse, no QGIS) — not the compatibility gate
```

The actual compatibility check is a **smoke test that imports every plugin module under both Qt5 (QGIS 3.x) and Qt6 (QGIS 4.x)**; `make test` only catches syntax errors.

Reload with the Plugin Reloader or restart QGIS. Enable it via *Plugins → Manage and Install Plugins*.

The full documentation site is built locally with `make docs` (dependencies in `requirements-docs.txt`).

## Usage in the QGIS Python Console

```python
import processing
processing.run("gisbr:read_municipality",
    {"CODE": "MG", "SIMPLIFIED": True, "OUTPUT": "memory:"})
```

> `YEAR` is an **enum**: the index in the available-years list, **not** the literal year. Omit it to use the most recent year.

## Cache

Downloaded files are stored in `QStandardPaths.CacheLocation` → `.../geobr-qgis/`. To force a re-download, tick *Update already-downloaded layers* in the panel, use the advanced `FORCE_DOWNLOAD` parameter of the `read_*` algorithms, or delete the folder. The Overpass cache expires after 30 days.

## Related

- [Desire Lines](https://github.com/d-camargo/desire_lines): uses GISBR to download the official highway network and the OpenStreetMap street network for traffic assignment.
- Changelog: [CHANGELOG.md](CHANGELOG.md) · Issues: [github.com/d-camargo/gisbr/issues](https://github.com/d-camargo/gisbr/issues)

## License

**GPL-3.0**.

---

# Português

[English](#gisbr) | **Português** | [Documentação](https://gisbr.dcamargo.com.br)

O GISBR traz dados espaciais oficiais do Brasil **para dentro do QGIS**, usando **apenas PyQGIS e a stdlib do Python** (com uma exceção opcional para Parquet). Ele faz duas coisas:

1. **Diagnóstico de Plano Diretor** — um painel (dock) que, dado um município (ou um recorte maior, até o Brasil inteiro), carrega as camadas oficiais necessárias para elaborar ou revisar o *Plano Diretor*: 75 fontes em 9 eixos temáticos.
2. **Espelho geobr / censobr** — acesso **"1 linha → 1 camada"** aos dados dos pacotes [**geobr**](https://github.com/ipeaGIT/geobr) e [**censobr**](https://github.com/ipeaGIT/censobr) (IPEA), como algoritmos de Processamento.

Todos os dados são entregues em **SIRGAS 2000 / EPSG:4674**.

## Instalação

No QGIS, vá em **Complementos → Gerenciar e Instalar Complementos**, procure por "GISBR" e instale. O QGIS avisa quando sai versão nova. As versões suportadas estão em [Requisitos](#requisitos).

## Diagnóstico de Plano Diretor

Abra o painel **GISBR** (botão na barra / *Complementos → GISBR*), escolha o recorte, marque as fontes desejadas (checkboxes agrupados por eixo), aponte um **GeoPackage** de destino e clique em **Carregar**. O GISBR baixa cada fonte filtrada pelo recorte, corta pelo polígono correspondente, grava uma camada por fonte no GeoPackage e adiciona ao projeto.

| Recorte | O que cobre | Sufixo das camadas |
|---|---|---|
| **Município** | Um município | `_<code>` |
| **Microrregião** / **Mesorregião** | Divisão regional do IBGE | `_micro<id>` / `_meso<id>` |
| **Região metropolitana** | Uma das 84 RMs catalogadas pelo IBGE | `_rm<id>` |
| **Estado** | Uma UF | `_uf<sigla>` |
| **Macrorregião de saúde** | Uma das 121 macrorregiões do Ministério da Saúde | `_macsaud<id>` |
| **Brasil** | 23 fontes nacionais, país inteiro e sem recorte | `_paisbr` |

Nos recortes com vários municípios, uma camada de limite (`rm_<id>`, `micro_<id>`…) é gravada junto, exceto no Brasil. As fontes pesadas ficam desabilitadas nas escalas maiores, e as fontes estaduais só aparecem dentro da UF delas (MG, GO, DF, RS, PR e SP).

- **75 fontes** em **9 eixos**: Transportes · Drenagem e Saneamento · Demografia · Ambiental · Educação · Saúde · Urbano · Político-administrativo · Agropecuária. Vêm de órgãos federais (IBGE, DNIT, ANA, SGB/CPRM, ANM, INCRA e outros), de geoserviços estaduais, do MapBiomas e do OpenStreetMap. Lista completa: [fontes de dados](https://gisbr.dcamargo.com.br/referencia/fontes/).
- **Conectores** (um por protocolo): **WFS**, **ArcGIS REST**, **OSM/Overpass**, **IBGE Agregados v3** (dados tabulares), **ZIP remoto**, **Cloud Optimized GeoTIFF** (MapBiomas), **arquivo local** (para bases atrás de login gov.br), **geobr** (v1/v2) e um **basemap de satélite** opcional (Esri World Imagery).
- **Redes oficiais roteáveis**: as camadas do DNIT, das rodovias estaduais (MG, PR, GO, SP) e das ferrovias são montadas como rede (links, nós, problemas e trechos removidos), com correções de geometria, sem os trechos planejados e sem repetir nas estaduais as rodovias federais.
- **Motor de rede viária do OSM**: a fonte `osm_vias` (eixo Transportes) monta a malha viária pela topologia real do OpenStreetMap — vias quebradas em arcos por nós compartilhados, redes veicular e a pé separadas — com uma camada de verificação de conectividade (ilhas, pontas soltas, mão única sem saída, cruzamentos sem nó) e o algoritmo de Processamento `gisbr:osm_network` para outros plugins reaproveitarem a mesma rede. Funciona por município, via Overpass, ou por região metropolitana, a partir de uma rede veicular pré-processada ([gisbr_base](https://github.com/d-camargo/gisbr_base)) que cobre as 84 RMs.
- **Motor de Pontos de Interesse do OSM**: a fonte `osm_pois` (eixo Urbano) baixa edificações, amenidades e POIs tipo estação via Overpass para o município selecionado — mesmo predicado de POIs do osm2gmns — gravando as camadas `osm_pois_<code>` (pontos) e `osm_pois_area_<code>` (footprints), com áreas em m²/ft²; o algoritmo `gisbr:export_poi_gmns` as exporta como um `poi.csv` pronto para o grid2demand. Veja o guia em [gisbr.dcamargo.com.br](https://gisbr.dcamargo.com.br). Os POIs só estão disponíveis por município.
- **Filtro no servidor** por município quando o serviço permite, mais um **recorte pelo polígono do município** no cliente (evita trazer vizinhos). Camadas vazias são puladas; bases já baixadas são puladas, salvo se marcar a opção de atualizar as camadas já baixadas.

## Espelho geobr / censobr

O plugin também é um **Processing Provider** (`gisbr`) com **57 algoritmos**:

- **Fase 1 (GeoPackage legacy v1.7.0)** — 26 algoritmos `read_*`: `read_country`, `read_state`, `read_municipality`, `read_census_tract`, `read_biomes`, `read_amazon`, `read_health_facilities`, `read_schools`, etc.
- **Fase 2 (Parquet v2.0.0 + censobr)** — 28 algoritmos `read_*_v2` (lidos via driver GDAL Parquet ou fallback opcional `pyarrow`), mais geografias só-v2 (`read_favela_v2`, `read_polling_places_v2`, `read_quilombola_land_v2`).
- **Integração e diagnóstico** — `join_censo` une os setores censitários do geobr com as tabelas demográficas do censobr pela chave `code_tract`; `export_poi_gmns` exporta as camadas de POIs do OSM como um `poi.csv` pronto para o grid2demand; `osm_network` monta a mesma topologia de rede viária municipal (links/nós/conectividade) do painel de diagnóstico, para outros plugins consumirem via `processing.run()`.

Cada `read_*` lê o catálogo oficial de metadados do IPEA, seleciona a URL por `geo`/`ano`/`simplificado`, baixa para um cache em disco com **cadeia de mirrors** (IPEA primário → espelho GitHub) e carrega como camada vetorial, filtrada por código/UF.

### Parâmetros comuns

| Param | Tipo | Observação |
|---|---|---|
| `YEAR` | enum | Populado do catálogo; default é o ano mais recente. |
| `CODE` | string | `"all"`, sigla (`"MG"`) ou código IBGE (`31`, `3106200`). |
| `SIMPLIFIED` | bool | Default `True` para renderização rápida. |
| `OUTPUT` | sink | Camada de saída. |

> Geografias particionadas por UF (ex.: `municipality`, `census_tract`) baixam **apenas o estado** quando `CODE` é fornecido, evitando o download do Brasil inteiro.

## Idioma

A interface segue a **localização do QGIS**: em português (pt) aparece a tradução **PT-BR**; em qualquer outro idioma, o **inglês** (idioma-fonte). Troque em *Configurações → Opções → Geral → Sobrepor localização do sistema* e reinicie o QGIS. Não há botão de idioma dentro do plugin.

## Vintage dos dados (ano de referência)

Distinga o **ano de referência dos dados** (vintage) da **data de extração** (quando o download foi feito):

- **geobr**: a Fase 1 referencia dados do IBGE até ~2020; a Fase 2, até 2022/2025.
- **Diagnóstico**: cada fonte tem sua própria vintage (ex.: a malha do DNIT vem na edição vigente, hoje `202610A`). Veja [docs/diagnostico-plano-diretor/fontes-detalhe.md](docs/diagnostico-plano-diretor/fontes-detalhe.md).

As camadas baixadas gravam a data do download na propriedade `data_extracao`, distinta do ano de referência do conjunto de dados.

## SIGEF / bases do INCRA

As parcelas certificadas do SIGEF não têm endpoint público: o serviço de exportação do INCRA (`https://certificacao.incra.gov.br/csv_shp/export_shp.py`) responde com a página de login do gov.br, e nenhum espelho oficial (INDE, geoservicos.incra.gov.br, dados.gov.br) as publica de forma anônima (medição de 23/08/2026 em [docs/diagnostico-plano-diretor/incra-sigef-acesso.md](docs/diagnostico-plano-diretor/incra-sigef-acesso.md)). Por isso o GISBR não pede e não guarda credencial nenhuma. Fluxo:

1. Logado com a sua conta gov.br, baixe o Shapefile das parcelas certificadas no serviço de exportação do INCRA;
2. Aponte o campo "Pasta de downloads manuais" do painel de diagnóstico para essa pasta (o padrão é a pasta Downloads do sistema);
3. Marque a fonte "INCRA/SIGEF" (eixo 8. Político-Administrativo) — o GISBR escolhe o arquivo mais recente que casar na pasta, recorta pelo polígono do município e grava no GeoPackage como qualquer outra fonte. Sem o arquivo, a fonte é pulada com um aviso dizendo onde obtê-lo.

## Requisitos

- QGIS **3.16+** e **QGIS 4.x (Qt6)** — o plugin declara `supportsQt6=True` e é testado nos dois ambientes, Qt5 e Qt6.
- Conexão com a internet para o primeiro download (usos seguintes usam o cache local).
- **Para Parquet (Fase 2 e as fontes só-v2 do diagnóstico)**: QGIS com suporte ao driver GDAL Parquet, ou `pyarrow` instalado como fallback opcional.

## Robustez de rede

- **Certificados embarcados**: o plugin traz as âncoras de confiança (CA) dos servidores que usa e as injeta de forma **aditiva**, por cima da loja de confiança do sistema (a verificação de certificado nunca é relaxada). A injeção vai para a configuração TLS padrão do processo do QGIS, então alcança também o basemap XYZ e outros complementos; detalhes em [docs/ssl-ipea-windows.md](docs/ssl-ipea-windows.md). É isso que resolve o erro "unable to find issuer certificate" numa instalação recente do Windows/OSGeo4W, onde a pilha OpenSSL usada pelo QGIS não busca raízes/intermediários na loja de certificados do Windows do jeito que um navegador faz.
- **Avisos de truncamento**: quando um serviço corta a resposta antes do total (WFS `numberMatched`, ArcGIS `maxRecordCount`), o log mostra um aviso e a camada resultante recebe a custom property `truncado`, em vez de carregar um conjunto parcial silenciosamente.
- **Erros reportados com HTTP 200**: servidores ArcGIS REST e WFS podem responder `200 OK` com um corpo de erro em vez de falhar no nível HTTP. Os conectores inspecionam esse corpo e propagam o código e a mensagem do próprio servidor, em vez de um "falha genérica ao abrir a camada".

## Instalação (desenvolvimento)

```bash
cd ~/Documentos/SIG/gisbr/   # ou onde estiver o repositório
make deploy        # symlink -> profiles/default/python/plugins/gisbr
make test          # checagem de sintaxe (ast.parse, sem QGIS) — não é o portão de compatibilidade
```

A verificação real de compatibilidade é um **smoke test que importa todos os módulos do plugin sob Qt5 (QGIS 3.x) e Qt6 (QGIS 4.x)**; o `make test` só pega erro de sintaxe.

Recarregue com o Plugin Reloader ou reinicie o QGIS. Ative em *Complementos → Gerenciar e Instalar*.

O site de documentação completo é gerado localmente com `make docs` (dependências em `requirements-docs.txt`).

## Uso no Console Python do QGIS

```python
import processing
processing.run("gisbr:read_municipality",
    {"CODE": "MG", "SIMPLIFIED": True, "OUTPUT": "memory:"})
```

> `YEAR` é um **enum**: o índice na lista de anos disponíveis, **não** o ano literal. Omita-o para usar o ano mais recente.

## Cache

Os arquivos baixados ficam em `QStandardPaths.CacheLocation` → `.../geobr-qgis/`. Para forçar um novo download, marque no painel a opção de atualizar as camadas já baixadas, use o parâmetro avançado `FORCE_DOWNLOAD` dos algoritmos `read_*` ou apague a pasta. O cache do Overpass expira em 30 dias.

## Relacionados

- [Desire Lines](https://github.com/d-camargo/desire_lines): usa o GISBR para baixar a malha rodoviária oficial e a malha viária do OpenStreetMap na alocação de tráfego.
- Histórico de versões: [CHANGELOG.md](CHANGELOG.md) (em inglês) · Issues: [github.com/d-camargo/gisbr/issues](https://github.com/d-camargo/gisbr/issues)

## Licença

**GPL-3.0**.
