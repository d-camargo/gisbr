# Medição da Escala Nacional (`pais` / Brasil)

Registro da medição empírica das fontes de cobertura nacional para liberar o recorte **Brasil** (`escala_max: "pais"`) no painel de diagnóstico e em `diagnostico.carregar_fontes` (Rodada 27, decisões D3 e D4).

- **Data da medição:** 2026-12-01
- **Status do documento:** Notas técnicas internas (pasta `docs/diagnostico-plano-diretor/` em `exclude_docs`, não publicada no site)

---

## 1. Critério e limites dos servidores (D3)

- **Nenhum conector pagina:** `wfs.py` e `arcgis_rest.py` apenas avisam quando a resposta vem truncada (`numberMatched`, `maxRecordCount`). O pedido nacional precisa caber inteiro numa única resposta, sem truncamento.
- **`CountDefault` dos servidores WFS (GetCapabilities):**
  - IBGE: `1.600.000`
  - SGB/CPRM: `1.000.000`
  - DNIT: `1.000.000`
  - Nenhuma fonte candidata chega perto desses tetos; o gargalo efetivo é o volume em MB na resposta GeoJSON.
- **Critério D3 para liberar em `pais`:**
  - cobertura nacional (sem `ufs`);
  - resposta nacional **≤ ~200 MB** e **≤ ~50 mil feições**;
  - **sem truncamento** (`maxRecordCount` / `CountDefault` acima do total);
  - bases `geobr` de arquivo nacional (ou fatiadas por UF com `CODE=all`) também entram, exceto as pesadas mantidas fora do escopo (`geobr_setores`, `geobr_favelas`, `geobr_locais_votacao`).

---

## 2. Medição nacional das fontes WFS e ArcGIS (Achado 3, 2026-12-01)

Feições contadas com `resultType=hits` (WFS) ou `returnCountOnly` (ArcGIS). Volume em MB e tempo medidos com um `GetFeature` completo em GeoJSON e `EPSG:4674`.

| Fonte | Feições BR | GeoJSON BR | Tempo | Veredito |
|---|---:|---:|---:|---|
| `ibge_bc250_ferrovias` | 500 | 5 MB | 1,4 s | **Brasil** |
| `ibge_aglomerados_subnormais` | 6.329 | 13 MB | 5,3 s | **Brasil** |
| `ibge_bc250_area_densa` | 8.394 | 17 MB | 5,1 s | **Brasil** |
| `sgb_risco` | 18.936 | 58 MB | 14,6 s | **Brasil** |
| `ibge_bc250_massa_dagua` | 46.533 | 144 MB | 29,6 s | **Brasil** |
| `dnit_snv` (vigência 2026-12-01) | 7.685 | 164 MB | 15,2 s | **Brasil** |
| `sgb_bacias` | 4.319 | 201 MB | 22,9 s | **Brasil** |
| `ibama_esgoto` / `ibama_agua` / `ibama_aterro` | 6 / 43 / 3 | — | — | **Brasil** (ArcGIS, `maxRecordCount` 2.000) |
| `ibge_bc250_rodovias` | 124.687 | — | — | fica Estado |
| `ibge_areas_urbanizadas` | 131.802 | — | — | fica Estado |
| `ibge_bdia_vegetacao` | 145.458 | — | — | fica Estado |
| `sgb_pocos_siagas` | 393.468 | — | — | fica Estado |
| `ana_hidrografia` | 2.411 | — | — | fica Estado: `maxRecordCount` 1.000 e o conector não pagina, então a resposta sai truncada |

---

## 3. Fontes liberadas em `escala_max: "pais"` (D4)

- **geobr (12):** `geobr_municipio`, `geobr_ponderacao`, `geobr_escolas`, `geobr_saude`, `geobr_biomas`, `geobr_ucs`, `geobr_terras_indigenas`, `geobr_risco`, `geobr_mancha_urbana`, `geobr_sede`, `geobr_bairros`, `geobr_quilombolas`.
- **WFS (7):** `dnit_snv`, `ibge_bc250_ferrovias`, `ibge_bc250_massa_dagua`, `ibge_bc250_area_densa`, `ibge_aglomerados_subnormais`, `sgb_bacias`, `sgb_risco`.
- **ArcGIS (3):** `ibama_esgoto`, `ibama_agua`, `ibama_aterro`.
- **Contexto (1):** `basemap_satelite`.

Todas as demais fontes mantêm a `escala_max` anterior (`minfra_ferrovias` e `icmbio_*` estavam indisponíveis na INDE na data desta medição e não subiram para `pais`; o servidor voltou a responder em 2026-12-29, e a escala nacional delas ainda não foi medida; `geobr_setores`, `geobr_favelas` e `geobr_locais_votacao` seguem em `estado`).
