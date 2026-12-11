"""Vista 4 — Curva de Retorno Marginal do Investimento Público & Ponto Ótimo (Cotovelo)."""

from __future__ import annotations

import streamlit as st

from app.components.charts import build_sensitivity_charts
from app.components.state import (
    fmt_dec,
    get_active_context,
    run_cached_sensitivity,
)
from app.components.ui import (
    render_executive_brief,
    render_kpi_card,
    render_page_header,
    render_section_heading,
)

ctx = get_active_context()
bundle = ctx["bundle"]
meta = bundle.metadata
unit_lbl = ctx["unit_lbl"]
radius_limit = ctx["radius_limit"]

render_page_header(
    eyebrow=f"Análise Orçamentária · Retorno Marginal ({meta['uf']})",
    title=f"Curva de Investimento — {ctx['equipment_label']}",
    subtitle="Identifica o ponto ótimo de investimento (cotovelo) onde cada novo equipamento entrega o maior ganho marginal antes da saturação do retorno.",
)

col_p1, col_p2, col_p3 = st.columns([2.0, 1.5, 1.1])
with col_p1:
    p_max = st.slider("Horizonte orçamentário (P máximo)", min_value=5, max_value=15, value=8, step=1)
with col_p2:
    demand_mode = st.selectbox(
        "Modelo de demanda",
        options=["hibrida", "populacional", "realizada"],
        format_func=lambda d: {
            "hibrida": "Híbrida (SIA + Piso 70%)",
            "populacional": "Populacional (IBGE)",
            "realizada": "Realizada (SIA 12m)",
        }[d],
    )
with col_p3:
    st.markdown("<div style='height: 1.85rem;'></div>", unsafe_allow_html=True)
    capacitated = st.toggle("Restrição de capacidade", value=True)

default_cap = float(meta.get("recommended_capacity_per_unit", 4400))

df_sens = run_cached_sensitivity(
    uf=ctx["uf"],
    equipment_key=ctx["equipment_key"],
    p_max=p_max,
    metric=ctx["metric"],
    radius_limit=radius_limit,
    demand_mode=demand_mode,
    eligibility_mode="infra_cnes",
    min_population=15000,
    capacitated=capacitated,
    capacity_per_unit=default_cap,
    allow_expansion_at_existing=True,
)

# Automatic elbow point detection on Hybrid curve (cumulative gain >= 68% of total gain)
hyb = df_sens[df_sens["model_type"] == "hybrid"].sort_values("p_new").reset_index(drop=True)
cov_col = "pop_covered_assigned_pct" if capacitated else "pop_covered_geo_pct"

base_dist = float(hyb.iloc[0]["avg_dist_km_demand"])
total_drop = float(base_dist - hyb.iloc[-1]["avg_dist_km_demand"])
elbow_p = min(5, p_max)
elbow_share = 0.0
if total_drop > 1e-6:
    for idx in range(1, len(hyb)):
        cum_drop = float(base_dist - hyb.iloc[idx]["avg_dist_km_demand"])
        share = 100.0 * cum_drop / total_drop
        if share >= 68.0:
            elbow_p = int(hyb.iloc[idx]["p_new"])
            elbow_share = share
            break
    if elbow_share == 0.0:
        elbow_share = 100.0 * (base_dist - float(hyb.iloc[elbow_p]["avg_dist_km_demand"])) / total_drop

elbow_row = hyb[hyb["p_new"] == elbow_p].iloc[0]
elbow_dist_drop = base_dist - float(elbow_row["avg_dist_km_demand"])
elbow_cov_gain = float(elbow_row[cov_col] - hyb.iloc[0][cov_col])
elbow_km_saved = float(hyb.iloc[0]["annual_patient_km_roundtrip"] - elbow_row["annual_patient_km_roundtrip"]) / 1e6

k1, k2, k3, k4 = st.columns(4)
with k1:
    render_kpi_card(
        label="Ponto ótimo (cotovelo)",
        value=f"P = {elbow_p} unid.",
        pill_text=f"{fmt_dec(elbow_share, 0)}% do ganho",
        pill_tone="pos",
        subtext=f"vs. teto de P = {p_max}",
    )
with k2:
    render_kpi_card(
        label="Distância média no cotovelo",
        value=f"{fmt_dec(elbow_row['avg_dist_km_demand'])} km",
        pill_text=f"-{fmt_dec(elbow_dist_drop)} km",
        pill_tone="pos" if elbow_dist_drop > 0 else "neutral",
        subtext=f"Baseline: {fmt_dec(base_dist)} km",
    )
with k3:
    render_kpi_card(
        label=f"Cobertura (≤ {int(radius_limit)} {unit_lbl})",
        value=f"{fmt_dec(elbow_row[cov_col])}%",
        pill_text=f"+{fmt_dec(elbow_cov_gain, 2)} p.p.",
        pill_tone="pos" if elbow_cov_gain > 0 else "neutral",
        subtext=f"Baseline: {fmt_dec(hyb.iloc[0][cov_col])}%",
    )
with k4:
    render_kpi_card(
        label="Km evitados / ano",
        value=f"{fmt_dec(elbow_km_saved, 2)}M km",
        pill_text="Ida e volta",
        pill_tone="neutral",
        subtext="Deslocamento evitado/ano",
    )

render_executive_brief(
    "Recomendação Orçamentária",
    [
        f"Os **{elbow_p} primeiros equipamentos** (estratégia Equilibrada) capturam **{fmt_dec(elbow_share, 0)}%** "
        f"de toda a redução de distância alcançada no horizonte de P = {p_max} unidades.",
        f"Esse lote inicial evita **{fmt_dec(elbow_km_saved, 2)} milhões de km/ano** de deslocamento (ida e volta) "
        f"e eleva a cobertura efetiva no raio alvo em **+{fmt_dec(elbow_cov_gain, 2)} pontos percentuais**.",
    ],
)

fig_dist, fig_cov, fig_marg = build_sensitivity_charts(df_sens, capacitated=capacitated)

tab_curves, tab_marg = st.tabs([
    "Curvas de Retorno (Distância & Cobertura)",
    "Ganho Marginal por Equipamento",
])

with tab_curves:
    sc1, sc2 = st.columns(2)
    with sc1:
        st.plotly_chart(fig_dist, width="stretch")
    with sc2:
        st.plotly_chart(fig_cov, width="stretch")

with tab_marg:
    st.plotly_chart(fig_marg, width="stretch")

    hyb_tbl = hyb.copy()
    hyb_tbl["ganho_dist_step_km"] = (-hyb_tbl["avg_dist_km_demand"].diff()).fillna(0.0).round(2)
    hyb_tbl["ganho_cov_step_pp"] = hyb_tbl[cov_col].diff().fillna(0.0).round(2)
    hyb_tbl["km_evitados_step_m"] = (-hyb_tbl["annual_patient_km_roundtrip"].diff() / 1e6).fillna(0.0).round(2)
    export_df = hyb_tbl[
        ["p_new", "avg_dist_km_demand", "ganho_dist_step_km", cov_col, "ganho_cov_step_pp", "km_evitados_step_m"]
    ].rename(
        columns={
            "p_new": "Equipamentos (P)",
            "avg_dist_km_demand": "Dist. Média (km)",
            "ganho_dist_step_km": "Ganho Marginal Dist. (km)",
            cov_col: "Cobertura no Raio (%)",
            "ganho_cov_step_pp": "Ganho Marginal Cob. (p.p.)",
            "km_evitados_step_m": "Km Evitados Adicionais (M/ano)",
        }
    )

    h_l, h_r = st.columns([3.0, 1.0])
    with h_l:
        render_section_heading(
            "Ganho Marginal Passo a Passo (Estratégia Equilibrada)",
            "Incremento isolado trazido por cada equipamento adicional de P = 0 até P máximo.",
        )
    with h_r:
        st.download_button(
            label="Exportar CSV",
            icon=":material/download:",
            data=export_df.to_csv(index=False, sep=";").encode("utf-8-sig"),
            file_name=f"curva_investimento_{ctx['uf']}_{ctx['equipment_key']}_P{p_max}.csv",
            mime="text/csv",
            width="stretch",
        )

    st.dataframe(export_df, width="stretch", hide_index=True)
