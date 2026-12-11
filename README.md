# 🏥 Localização Ótima de Equipamentos de Alta Complexidade no SUS (Pesquisa Operacional)

Produto de dados ponta a ponta que combina **Engenharia de Dados com microdados reais do SUS** (`CNES` + `SIA-SUS` + `IBGE`), **matriz rodoviária real** (`OSRM / OpenStreetMap`) e **Otimização Matemática (Programação Linear Inteira Mista — MILP com HiGHS)** para diagnosticar gargalos assistenciais e recomendar onde instalar novos equipamentos de alta complexidade no **Rio Grande do Sul (497 municípios)**.

> **Transferibilidade de negócio:** A formulação matemática (*Capacitated Brownfield p-Median* e *MCLP*) é estruturalmente idêntica a problemas de abertura de lojas, dimensionamento de Centros de Distribuição (CDs) e otimização de malha logística sob restrição de capacidade.

---

## Principais Descobertas no Rio Grande do Sul (Tomógrafos Computadorizados)

Com base nos dados oficiais do **CNES (`202610`)**, **12 meses de produção ambulatorial do SIA-SUS (`202508`–`202607`)**, **Censo IBGE 2022** e **247.009 rotas rodoviárias reais OSRM (0% fallback)**:

| Indicador da Rede Atual (*As-Is*) | Valor Real (RS) |
| :--- | :---: |
| Municípios / População (IBGE 2022) | **497** / **10.882.965 hab.** |
| Tomógrafos SUS em uso (CNES `202610`)* | **259 aparelhos** em **126 municípios polos** |
| Exames de Tomografia aprovados no SIA-SUS (12 meses) | **961.509 exames** (`88,35 / 1.000 hab.`) |
| Exames realizados fora do município de residência | **35,73%** (média de **63,4 km** só de ida) |
| Distância teórica ao polo mais próximo vs. Distância real SIA | **5,7 km** (geográfica) vs. **22,7 km** (real SIA — **4× maior**) |
| Desertos geográficos puros (> 60 km de qualquer polo) | **20 municípios** (**139.692 hab.** / `1,28%`) |

*\*Inclui reconciliação da **Portaria SAES/MS nº 3.695/2026**, que desagregou o código legado `CODEQUIP=11` nos subcódigos por canais `26`–`30` (excluindo `31`, simulador de radioterapia).*

### O que a Otimização Matemática (MILP) Revelou

Uma análise puramente geográfica concluiria que 98,7% do RS já está coberto em até 60 km. Porém, ao incorporar a **capacidade empírica real dos aparelhos** (`4.400 exames/ano`, calibrada no P75 da produção real do estado), o modelo MILP prova que o principal gargalo do RS é **saturação de capacidade na Região Metropolitana de Porto Alegre (RMPA) e Litoral Norte**, obrigando pacientes a se deslocarem para o interior:

| Estratégia (P = 5 novos tomógrafos, Raio = 60 km) | Tempo Solver | Distância Média | Cobertura no Raio | Economia Anual (Ida/Volta) | Polos Recomendados |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **p-Mediana Capacitada** *(Eficiência Logística)* | **1,08 s** | `28,97 → 22,94 km` (**-20,8%**) | `83,3% → 91,9%` (**+8,6 p.p.**) | **12,25 M km/ano** | Viamão (+2), Balneário Pinhal, Três Cachoeiras, Xangri-lá |
| **MCLP Capacitado** *(Equidade c/ Capacidade)* | **0,21 s** | `9,25 → 9,05 km` | `92,0% → 93,2%` | Reduz déficit em 60 km | Porto Alegre (+2), Cachoeirinha (+2), Alvorada |
| **MCLP Não-Capacitado** *(Desertos Geográficos)* | **0,01 s** | Foco interior | `98,72% → 99,63%` (**+99,6 mil hab.**) | Elimina desertos > 60 km | Dom Pedrito, Pinheiro Machado, São José dos Ausentes, Tavares, Lavras do Sul |

---

## Arquitetura do Projeto

```text
DATASUS (PySUS Cloud/Parquet: CNES EQ/ST + 12m SIA-PA)
IBGE API (Localidades + Censo 2022 + Sedes + GeoJSON)   ──► Silver (Parquet) ──► Gold (DuckDB + 3,16 MB Parquet)
OSRM Table API (247.009 pares rodoviários em lotes)                                       │
                                                                                          ▼
                                                                    ┌────────────────────────────────────────┐
                                                                    │  Motor MILP (HiGHS / SciPy Sparse)     │
                                                                    │  • p-Mediana Capacitada Brownfield     │
                                                                    │  • MCLP Capacitado & Não-Capacitado    │
                                                                    │  • Modelo Híbrido + Curva Marginal (P) │
                                                                    └───────────────────┬────────────────────┘
                                                                                        ▼
                                                                    ┌────────────────────────────────────────┐
                                                                    │  App Interativo (Streamlit · 6 Vistas) │
                                                                    │  1. Panorama da Rede + Fluxos PyDeck   │
                                                                    │  2. Auditoria CNES × SIA & Custo TFD   │
                                                                    │  3. Raio-X Municipal (497 cidades)     │
                                                                    │  4. Simulador PO + Trade-off 3 Modelos │
                                                                    │  5. Curva de Investimento (Cotovelo)   │
                                                                    │  6. Metodologia, LaTeX & Limitações    │
                                                                    └────────────────────────────────────────┘
```

### Estrutura de Pastas

```text
sus-equipment-location/
├── app/
│   ├── main.py                  # Roteador st.navigation + logo oficial SUS
│   ├── assets/                  # Logo oficial SUS em SVG (dark mode)
│   ├── components/
│   │   ├── ui.py                # Sistema de design editorial (tipografia, KPI cards, layout)
│   │   ├── state.py             # Filtros globais na sidebar e cache do solver MILP
│   │   ├── maps.py              # Mapas coropléticos (Plotly) e fluxos 3D (PyDeck)
│   │   └── charts.py            # Gráficos regionais, auditoria CNES×SIA e curvas de retorno
│   └── views/
│       ├── panorama.py          # Panorama da Rede & Desigualdade Regional
│       ├── auditoria.py         # Gargalos, Saturação, Inoperantes CNES e TFD
│       ├── municipio.py         # Raio-X individual para os 497 municípios
│       ├── simulador.py         # Simulador de Alocação Ótima (PO / MILP)
│       ├── investimento.py      # Curva de Retorno Marginal & Ponto Ótimo (Cotovelo)
│       └── metodologia.py       # Fontes, calibração empírica, fórmulas LaTeX e limitações
├── src/
│   ├── config.py                # Perfis parametrizáveis (Tomógrafo, Ressonância, Hemodiálise)
│   ├── cli.py                   # CLI para reexecutar qualquer etapa do pipeline
│   ├── ingestion/               # ibge.py, datasus.py (PySUS + DuckDB), osrm.py (batch + cache)
│   ├── transform/               # build_gold.py (Camada Gold em DuckDB + Parquet)
│   ├── analytics/               # diagnostics.py (Métricas As-Is, auditoria e bridge MILP)
│   └── optimization/            # models.py (MILP vetorizado com cortes fortes x_ij <= y_j)
├── tests/
│   ├── test_app_pages.py        # Smoke test das 6 vistas via st.navigation (AppTest)
│   ├── test_optimization.py     # Testes unitários em instâncias com ótimo analítico conhecido
│   └── test_gold_and_pipeline.py# Testes de integridade dos dados reais do RS e benchmark MILP
├── data/gold/                   # Camada Gold (~3,4 MB: Tomógrafo, Ressonância e Hemodiálise)
├── docs/methodology.md          # Formulação matemática completa e notas metodológicas
├── pyproject.toml
└── requirements.txt             # Dependências leves para deploy no Streamlit Community Cloud
```

---

## Como Executar Localmente

### 1. Instalar dependências

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### 2. Abrir o App Interativo (usando a camada Gold já gerada)

```powershell
streamlit run app/main.py
```

### 3. Reproduzir o Pipeline Completo do Zero (ou rodar para outro Estado / Equipamento)

```powershell
# Pipeline completo para o RS (Tomógrafo)
python -m src.cli all --uf RS --equipment tomografo --months 12

# Trocar para Ressonância Magnética no RS (reaproveita matriz OSRM e SIA-PA já baixados!)
python -m src.cli transform --uf RS --equipment ressonancia

# Rodar para outro estado (ex.: Paraná)
python -m src.cli all --uf PR --equipment tomografo --months 12
```

### 4. Executar a Suíte de Testes (Unitários + Integração Real)

```powershell
pytest -v
```

---

## Decisões Técnicas e Limitações Transparentes

1. **Mudança regulatória de 2026 no CNES (`Portaria SAES/MS nº 3.695/2026`):** O código único legado `11` de tomógrafos passou a ser gradualmente migrado para códigos por número de canais (`26` a `30`). Consolidar todos os códigos ativos evita subestimar em ~35% o parque instalado real do RS.
2. **Demanda reprimida no SIA-SUS:** Como o SIA mede apenas exames efetivamente realizados, desertos assistenciais apresentam produção artificialmente baixa. O modo **Demanda Híbrida** aplica um piso de 70% da taxa estadual per capita para evitar perpetuar desigualdades.
3. **CNES autodeclaratório:** Equipamentos inoperantes podem permanecer declarados em uso (`QT_USO`); por isso o diagnóstico cruza inventário CNES com produção real aprovada no SIA.
4. **Endereços sob LGPD:** A matriz rodoviária usa coordenadas oficiais das **sedes municipais do IBGE** (mais precisas que centroides geométricos de polígonos) roteadas na malha real do OpenStreetMap via OSRM.
5. **Performance MILP interativa:** A inclusão de **cortes fortes de vinculação ($x_{ij} \le y_j$)** para candidatos sem equipamento prévio reduziu o tempo de resolução da p-Mediana Capacitada (497 municípios) de >30 s para **~1,1 s** no solver HiGHS.

---

## Deploy Gratuito (Streamlit Community Cloud)

A pasta `data/gold/` pesa apenas **3,16 MB** e contém todos os arquivos necessários (`gold_municipios`, `gold_fluxos_reais`, `gold_matrix`, `gold_malha` e `gold_metadata`). Basta publicar o repositório no GitHub e apontar o Streamlit Community Cloud para `app/main.py` usando `requirements.txt`.
