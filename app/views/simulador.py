"""Vista 3 — Simulador de Alocação Ótima (PO / MILP) com Popover Limpo e Abas Focadas."""

from __future__ import annotations

import streamlit as st

from app.components.charts import build_distance_distribution_chart
from app.components.maps import build_optimized_comparison_map
from app.components.state import (
    STRATEGY_LABELS,
    fmt_brl_compact,
    fmt_dec,
    fmt_int,
    get_active_context,
    run_cached_optimization,
    run_cached_strategy_comparison,
)
from app.components.ui import render_kpi_card, render_page_header, render_section_heading

ctx = get_active_context()
bundle = ctx["bundle"]
meta = bundle.metadata
unit_lbl = ctx["unit_lbl"]
radius_limit = ctx["radius_limit"]

render_page_header(
    eyebrow=f"Pesquisa Operacional · Solver HiGHS MILP ({meta['uf']})",
    title=f"Simulador de Alocação — {ctx['equipment_label']}",
    subtitle="Otimiza a localização de P novos equipamentos equilibrando redução de deslocamento, equidade regional e capacidade instalada.",
)

# Single streamlined toolbar row + st.popover for advanced technical knobs
col_s1, col_s2, col_s3 = st.columns([2.2, 1.8, 1.0])
with col_s1:
    model_type = st.selectbox(
        "Objetivo da política pública",
        options=["hybrid", "p_median", "mclp"],
        index=0,
        format_func=lambda m: STRATEGY_LABELS[m],
    )
with col_s2:
    p_new = st.slider("Novos equipamentos (P)", min_value=1, max_value=20, value=5, step=1)
with col_s3:
    st.markdown("<div style='height: 1.72rem;'></div>", unsafe_allow_html=True)
    with st.popover("Premissas", icon=":material/tune:", width="stretch"):
        demand_mode = st.selectbox(
            "Modelo de demanda",
            options=["hibrida", "populacional", "realizada"],
            format_func=lambda d: {
                "hibrida": "Híbrida (SIA + Piso 70%)",
                "populacional": "Populacional (IBGE)",
                "realizada": "Realizada (SIA 12m)",
            }[d],
        )
        eligibility_mode = st.selectbox(
            "Elegibilidade de candidatos",
            options=["infra_cnes", "pop_minima", "todos"],
            format_func=lambda e: {
                "infra_cnes": "Infraestrutura CNES",
                "pop_minima": "População mínima",
                "todos": "Todos os 497 municípios",
            }[e],
        )
        min_population = (
            st.slider("População mínima", 5000, 100000, 15000, step=5000)
            if eligibility_mode == "pop_minima"
            else 15000
        )
        capacitated = st.checkbox("Restrição de capacidade", value=True)
        default_cap = int(meta.get("recommended_capacity_per_unit", 4400))
        capacity_per_unit = float(
            st.slider(
                "Capacidade / unid. (exames/ano)",
                min_value=max(500, int(default_cap * 0.3)),
                max_value=max(20000, int(default_cap * 3)),
                value=default_cap,
                step=max(100, int(default_cap // 10)),
                disabled=not capacitated,
            )
        )
        allow_expansion = st.checkbox("Permitir reforço em polos existentes", value=True, disabled=not capacitated)
        max_new_per_mun = int(
            st.number_input("Máx. novos / município", min_value=1, max_value=5, value=2, disabled=not capacitated)
        )
        hybrid_weight = st.slider(
            "Peso de equidade (Híbrido)",
            min_value=0.1,
            max_value=1.0,
            value=0.5,
            step=0.1,
            disabled=(model_type != "hybrid"),
        )
        tfd_cost_km = float(
            st.number_input("Custo TFD (R$/km)", min_value=0.10, max_value=5.00, value=0.85, step=0.10)
        )

res_base, res_opt, gains = run_cached_optimization(
    uf=ctx["uf"],
    equipment_key=ctx["equipment_key"],
    model_type=model_type,
    p_new=p_new,
    metric=ctx["metric"],
    radius_limit=radius_limit,
    demand_mode=demand_mode,
    eligibility_mode=eligibility_mode,
    min_population=min_population,
    capacitated=capacitated,
    capacity_per_unit=capacity_per_unit,
    allow_expansion_at_existing=allow_expansion,
    max_new_per_municipality=max_new_per_mun,
    hybrid_equity_weight=hybrid_weight,
)

# 4 clean KPI cards
cov_key = "pop_covered_assigned_pct" if capacitated else "pop_covered_geo_pct"
cov_gain_key = "pop_coverage_gain_assigned_pp" if capacitated else "pop_coverage_gain_geo_pp"
cov_pop_key = "pop_newly_covered_assigned" if capacitated else "pop_newly_covered_geo"
km_saved_m = gains["annual_km_saved_roundtrip"] / 1e6
tfd_saved_brl = max(0.0, gains["annual_km_saved_roundtrip"] * tfd_cost_km)

k1, k2, k3, k4 = st.columns(4)
with k1:
    render_kpi_card(
        label="Distância média (demanda)",
        value=f"{fmt_dec(res_opt.kpis['avg_dist_km_demand'])} km",
        pill_text=f"-{fmt_dec(gains['km_saved_pct'])}%",
        pill_tone="pos" if gains["km_saved_per_patient"] > 0 else "neutral",
        subtext=f"-{fmt_dec(gains['km_saved_per_patient'])} km · -{fmt_dec(gains['min_saved_per_patient'])} min",
    )
with k2:
    render_kpi_card(
        label=f"Cobertura efetiva (≤ {int(radius_limit)} {unit_lbl})",
        value=f"{fmt_dec(res_opt.kpis[cov_key])}%",
        pill_text=f"+{fmt_dec(gains[cov_gain_key], 2)} p.p.",
        pill_tone="pos" if gains[cov_gain_key] > 0 else "neutral",
        subtext=f"+{fmt_int(gains[cov_pop_key])} habitantes",
    )
with k3:
    render_kpi_card(
        label="Economia anual estimada (TFD)",
        value=fmt_brl_compact(tfd_saved_brl),
        pill_text=f"{fmt_dec(km_saved_m, 2)}M km",
        pill_tone="pos" if km_saved_m > 0 else "neutral",
        subtext=f"{fmt_int(gains['annual_hours_saved_roundtrip'])} h/ano evitadas",
    )
with k4:
    render_kpi_card(
        label="Polos selecionados (MILP)",
        value=f"{len(res_opt.selected_hubs_df)} cidades",
        pill_text=f"{res_opt.solve_time_sec:.2f}s · {res_opt.status.upper()}",
        pill_tone="neutral",
        subtext=f"+{int(res_opt.kpis['n_new_units'])} equipamentos",
    )

if res_opt.kpis["unmet_demand_pct"] > 0.1 and model_type != "mclp":
    st.warning(
        f"Com capacidade de {fmt_int(capacity_per_unit)} exames/ano, {fmt_dec(res_opt.kpis['unmet_demand_pct'])}% "
        f"da demanda ainda excede a capacidade instalada (antes: {fmt_dec(res_base.kpis['unmet_demand_pct'])}%)."
    )

st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)

tab_plan, tab_comp, tab_all = st.tabs([
    "Mapa de Impacto & Plano",
    "Comparativo das 3 Estratégias",
    "Impacto nos 497 Municípios",
])

with tab_plan:
    m_l, m_r = st.columns([2.2, 2.0])
    with m_l:
        opt_map_mode = st.segmented_control(
            "Modo do mapa",
            options=["gain", "coverage"],
            default="gain",
            format_func=lambda m: "Ganho Real de Acesso" if m == "gain" else "Status no Raio Alvo",
            label_visibility="collapsed",
        )
        if not opt_map_mode:
            opt_map_mode = "gain"
    with m_r:
        st.markdown(
            '<div class="map-legend" style="justify-content:flex-end;">'
            '<span><span class="map-dot" style="background:#10b981;"></span>Novo Polo Regional</span>'
            '<span><span class="map-dot" style="background:#f59e0b;"></span>Reforço de Capacidade</span>'
            '<span><span class="map-dot" style="background:#60a5fa;"></span>Polo Existente</span>'
            '</div>',
            unsafe_allow_html=True,
        )

    st.plotly_chart(
        build_optimized_comparison_map(
            df_mun=bundle.df_mun,
            geojson=bundle.geojson,
            baseline_alloc=res_base.allocations_df,
            optimized_alloc=res_opt.allocations_df,
            radius_limit=radius_limit,
            metric=ctx["metric"],
            map_mode=opt_map_mode,
        ),
        width="stretch",
    )

    h_l, h_r = st.columns([3.0, 1.0])
    with h_l:
        render_section_heading(
            f"Plano de Alocação Recomendado ({len(res_opt.selected_hubs_df)} municípios)",
            "Cada município selecionado traz o tipo de intervenção e a justificativa operacional do otimizador.",
        )
    with h_r:
        csv_bytes = res_opt.selected_hubs_df.to_csv(index=False, sep=";").encode("utf-8-sig")
        st.download_button(
            label="Exportar CSV",
            icon=":material/download:",
            data=csv_bytes,
            file_name=f"plano_alocacao_{ctx['uf']}_{ctx['equipment_key']}_{model_type}_P{p_new}.csv",
            mime="text/csv",
            width="stretch",
        )

    st.dataframe(
        res_opt.selected_hubs_df[
            [
                "nome_municipio",
                "tipo_intervencao",
                "equipamentos_existentes",
                "novos_equipamentos",
                "municipios_atendidos",
                "populacao_atendida",
                "ocupacao_pct",
                "justificativa",
            ]
        ].rename(
            columns={
                "nome_municipio": "Município",
                "tipo_intervencao": "Intervenção",
                "equipamentos_existentes": "Exist.",
                "novos_equipamentos": "Novos (+)",
                "municipios_atendidos": "Mun. Atend.",
                "populacao_atendida": "Pop. Atendida",
                "ocupacao_pct": "Ocup. (%)",
                "justificativa": "Justificativa",
            }
        ),
        width="stretch",
        hide_index=True,
    )

with tab_comp:
    render_section_heading(
        f"Trade-off de Políticas Públicas para P = {p_new} Equipamentos",
        "Compara lado a lado as 3 formulações MILP sob exatamente o mesmo orçamento e premissas.",
    )
    df_comp3 = run_cached_strategy_comparison(
        uf=ctx["uf"],
        equipment_key=ctx["equipment_key"],
        p_new=p_new,
        metric=ctx["metric"],
        radius_limit=radius_limit,
        demand_mode=demand_mode,
        eligibility_mode=eligibility_mode,
        min_population=min_population,
        capacitated=capacitated,
        capacity_per_unit=capacity_per_unit,
        allow_expansion_at_existing=allow_expansion,
        max_new_per_municipality=max_new_per_mun,
        hybrid_equity_weight=hybrid_weight,
    )
    st.dataframe(df_comp3.drop(columns=["model_type"]), width="stretch", hide_index=True)

    st.plotly_chart(
        build_distance_distribution_chart(
            res_base.allocations_df,
            res_opt.allocations_df,
            radius_limit=radius_limit,
            metric=ctx["metric"],
        ),
        width="stretch",
    )

with tab_all:
    q_city = st.text_input("Filtrar município ou polo destino", placeholder="Digite o nome do município...")
    comp_df = res_opt.allocations_df[
        ["nome_municipio", "populacao", "polo_destino_nome", "distancia_km", "tempo_min", "coberto_no_raio"]
    ].copy()
    comp_df["antes_km"] = res_base.allocations_df["distancia_km"].round(1)
    comp_df["depois_km"] = comp_df["distancia_km"].round(1)
    comp_df["economia_km"] = (comp_df["antes_km"] - comp_df["depois_km"]).round(1)
    if q_city.strip():
        ql = q_city.strip().lower()
        comp_df = comp_df[
            comp_df["nome_municipio"].str.lower().str.contains(ql, na=False)
            | comp_df["polo_destino_nome"].str.lower().str.contains(ql, na=False)
        ]
    comp_df = comp_df.sort_values("economia_km", ascending=False)
    st.dataframe(
        comp_df[
            ["nome_municipio", "populacao", "polo_destino_nome", "antes_km", "depois_km", "economia_km", "coberto_no_raio"]
        ].rename(
            columns={
                "nome_municipio": "Município",
                "populacao": "População",
                "polo_destino_nome": "Novo Polo Alocado",
                "antes_km": "Antes (km)",
                "depois_km": "Depois (km)",
                "economia_km": "Economia (km)",
                "coberto_no_raio": "No Raio",
            }
        ),
        width="stretch",
        height=460,
        hide_index=True,
    )
