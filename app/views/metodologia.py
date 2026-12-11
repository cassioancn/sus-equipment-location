"""Vista 6 — Metodologia, Formulação Matemática MILP, Fontes Oficiais e Transparência."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app.components.state import fmt_int, get_active_context
from app.components.ui import render_kpi_card, render_page_header, render_section_heading

ctx = get_active_context()
bundle = ctx["bundle"]
meta = bundle.metadata

render_page_header(
    eyebrow="Documentação Técnica · Transparência Metodológica",
    title=f"Metodologia & Dados — {ctx['equipment_label']}",
    subtitle="Proveniência das bases abertas integradas (CNES, SIA-SUS, IBGE, OSRM), formulações matemáticas de Pesquisa Operacional (HiGHS) e limitações conhecidas.",
)

sia_span = f"{meta['sia_competences'][0]} – {meta['sia_competences'][-1]}" if meta["sia_competences"] else "N/A"

m1, m2, m3, m4 = st.columns(4)
with m1:
    render_kpi_card(
        label="Competência CNES (EQ/ST)",
        value=str(meta["cnes_competence"]),
        pill_text=f"{meta['n_eligible_infra_municipalities']} elegíveis",
        pill_tone="neutral",
        subtext="Infra hospitalar/SADT",
    )
with m2:
    render_kpi_card(
        label="Janela SIA-SUS",
        value=sia_span,
        pill_text="12 meses",
        pill_tone="neutral",
        subtext=f"{fmt_int(meta['total_realized_exams_12m'])} exames",
    )
with m3:
    render_kpi_card(
        label="Rotas reais OSRM",
        value=f"{100.0 - meta['osrm_fallback_pct']:.2f}%",
        pill_text="Malha OSM",
        pill_tone="pos",
        subtext=f"{fmt_int(meta['osrm_total_pairs'])} pares OD",
    )
with m4:
    render_kpi_card(
        label="Capacidade empírica P75",
        value=f"{fmt_int(meta['empirical_capacity_p75'])} /ano",
        pill_text=f"Ref: {fmt_int(meta['recommended_capacity_per_unit'])}",
        pill_tone="neutral",
        subtext=f"Mediana: {fmt_int(meta['empirical_capacity_p50'])}",
    )

st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)

tab_sources, tab_milp, tab_limits = st.tabs([
    "Fontes & Calibração",
    "Formulação MILP (LaTeX)",
    "Limitações dos Dados",
])

with tab_sources:
    codes_str = ", ".join(meta.get("cnes_codequips", []))
    c_left, c_right = st.columns([1.4, 1.0])
    with c_left:
        render_section_heading(
            "Proveniência das Bases Abertas do SUS",
            "Pipeline Medallion auditável (Bronze → Silver → Gold) a partir de microdados oficiais DATASUS e IBGE.",
        )
        st.markdown(
            f"""
            - **CNES (`EQ` e `ST`):** Equipamentos códigos `{codes_str}` ({meta['equipment_display_name']}, consolidando códigos legados e subcódigos da **Portaria SAES/MS nº 3.695/2026**), filtrados por `IND_SUS = 1` e `QT_USO > 0`. Os estabelecimentos (`ST`) definem elegibilidade de infraestrutura hospitalar/SADT (**{meta['n_eligible_infra_municipalities']}** municípios elegíveis em {meta['uf']}).
            - **SIA-SUS (`PA`):** Produção ambulatorial aprovada (`PA_PROC_ID LIKE '{meta['sia_proc_prefix']}%'`) cruzando município de residência (`PA_MUNPCN`) × município de atendimento (`PA_UFMUN`). Taxa estadual observada: **{meta['state_rate_per_1000_hab']} exames / 1.000 hab./ano**.
            - **IBGE + OSRM:** População do Censo 2022 (`{fmt_int(meta['total_population'])}` hab. em `{meta['n_municipalities']}` municípios) roteada na malha rodoviária real do OpenStreetMap via OSRM (`/table/v1/driving/`).
            """
        )

    with c_right:
        render_section_heading(
            "Calibração Empírica de Capacidade",
            "Distribuição de exames/ano por máquina ativa observada na rede SIA-SUS × CNES.",
        )
        cal_df = pd.DataFrame(
            [
                {"Parâmetro": "Mediana estadual (P50)", "Valor": f"{fmt_int(meta['empirical_capacity_p50'])} exames/ano"},
                {"Parâmetro": "Média estadual", "Valor": f"{fmt_int(meta['empirical_capacity_mean'])} exames/ano"},
                {"Parâmetro": "Percentil 75 (P75)", "Valor": f"{fmt_int(meta['empirical_capacity_p75'])} exames/ano"},
                {"Parâmetro": "Capacidade recomendada (Simulador)", "Valor": f"{fmt_int(meta['recommended_capacity_per_unit'])} exames/ano"},
                {"Parâmetro": "Taxa estadual realizada", "Valor": f"{meta['state_rate_per_1000_hab']} exames / 1k hab."},
            ]
        )
        st.dataframe(cal_df, width="stretch", hide_index=True)

with tab_milp:
    render_section_heading(
        "Modelos de Programação Linear Inteira Mista (MILP Brownfield — HiGHS)",
        "Os modelos preservam integralmente os equipamentos já instalados e otimizam a alocação de até P novas unidades.",
    )

    st.markdown("**1. p-Mediana Capacitada com Expansão (Eficiência Logística)**")
    st.latex(r"\min \sum_{i \in I} \sum_{j \in S} w_i \, d_{ij} \, x_{ij} + M \sum_{i \in I} w_i \, u_i")
    st.latex(
        r"\text{s.a.} \quad \sum_{j \in S} x_{ij} + u_i = 1 \; (\forall i), \quad "
        r"\sum_{i \in I} w_i x_{ij} \le C(E_j + y_j) \; (\forall j), \quad "
        r"\sum_{j \in J} y_j \le P, \quad y_j \in \{0,\dots,U_j\}, \; x_{ij}, u_i \in [0,1]"
    )

    st.markdown("**2. MCLP Capacitado (Cobertura Máxima dentro do Raio R_max — Equidade)**")
    st.latex(
        r"\max \sum_{i \in I} \sum_{j \in N_i} w_i \left(1 - \varepsilon \frac{d_{ij}}{R_{\max}+1}\right) x_{ij}"
        r"\qquad \text{onde } N_i = \{j \in S : d_{ij} \le R_{\max}\}"
    )

    st.markdown("**3. Modelo Híbrido (Equilibrado — Eficiência + Equidade)**")
    st.latex(
        r"c_{ij}^{\text{híb}} = d_{ij} + \lambda \cdot \alpha \cdot \max(0,\; d_{ij} - R_{\max})"
    )

with tab_limits:
    render_section_heading(
        "Limitações Conhecidas dos Dados Abertos do SUS",
        "Premissas transparentes para interpretação técnica e tomada de decisão gestora.",
    )
    st.markdown(
        """
        1. **CNES é autodeclaratório:** Equipamentos inoperantes ou em manutenção frequentemente permanecem marcados como "em uso" (`QT_USO`) por meses. Por isso a plataforma inclui a vista **Auditoria da Rede**, cruzando CNES × SIA-SUS para sinalizar unidades suspeitas de inoperância ou subutilização.
        2. **Demanda reprimida no SIA-SUS:** O SIA registra apenas pacientes que *conseguiram* realizar o exame. Municípios muito distantes apresentam taxa per capita artificialmente baixa. O modo **Demanda Híbrida** corrige esse viés impondo um piso mínimo de 70% da taxa estadual per capita.
        3. **Subnotificação de deslocamento ("endereço de parente"):** Pacientes do interior ocasionalmente informam o endereço de familiares no município polo para agilizar o agendamento, o que tende a subestimar o deslocamento real observado nos fluxos SIA.
        4. **Granularidade municipal (sedes):** Por questões de LGPD, não há endereço residencial do paciente nos microdados abertos; assume-se o deslocamento rodoviário entre sedes municipais via OSRM.
        """
    )
