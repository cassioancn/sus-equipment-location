"""Vista 2 — Auditoria da Rede Atual: Saturação, Possíveis Inoperantes CNES, Demanda Reprimida e TFD."""

from __future__ import annotations

import streamlit as st

from app.components.charts import build_distance_vs_access_scatter, build_hub_audit_scatter
from app.components.state import (
    fmt_brl_compact,
    fmt_dec,
    fmt_int,
    get_active_context,
    get_as_is_diagnostics,
)
from app.components.ui import render_kpi_card, render_page_header, render_section_heading

ctx = get_active_context()
bundle = ctx["bundle"]
meta = bundle.metadata

render_page_header(
    eyebrow=f"Auditoria Operacional · CNES × SIA-SUS ({meta['uf']})",
    title=f"Gargalos & Demanda Reprimida — {ctx['equipment_label']}",
    subtitle="Confronta o inventário autodeclaratório do CNES com a produção aprovada no SIA-SUS para detectar sobrecarga, ociosidade e custo de TFD.",
)

diag = get_as_is_diagnostics(ctx["uf"], ctx["equipment_key"], ctx["radius_limit"], ctx["metric"])
s = diag["summary"]
hubs_df = diag["top_hubs_df"]
repressed_df = diag["repressed_df"]

tfd_cost_per_km = float(st.session_state.get("tfd_cost_km_global", 0.85))
tfd_cost_est = s["tfd_total_km_roundtrip"] * tfd_cost_per_km

# 4 clean KPI cards
k1, k2, k3, k4 = st.columns(4)
with k1:
    render_kpi_card(
        label="Polos saturados (>115%)",
        value=fmt_int(s["n_polos_saturados"]),
        pill_text=f"{100.0 * s['n_polos_saturados'] / max(s['n_polos_ativos'], 1):.0f}% dos polos",
        pill_tone="neg" if s["n_polos_saturados"] > 0 else "pos",
        subtext=f"de {s['n_polos_ativos']} ativos",
    )
with k2:
    render_kpi_card(
        label="Subutilizados / Inoperantes",
        value=fmt_int(s["n_polos_subutilizados"]),
        pill_text="CNES × SIA",
        pill_tone="warn" if s["n_polos_subutilizados"] > 0 else "pos",
        subtext="Produção < 25% mediana",
    )
with k3:
    render_kpi_card(
        label="Demanda reprimida estimada",
        value=f"{fmt_int(s['total_repressed_exams'])}",
        pill_text="exames / ano",
        pill_tone="neutral",
        subtext="Abaixo do piso de 70% RS",
    )
with k4:
    render_kpi_card(
        label="Custo anual estimado de TFD",
        value=fmt_brl_compact(tfd_cost_est),
        pill_text=f"{fmt_dec(s['tfd_total_km_roundtrip']/1e6, 2)}M km",
        pill_tone="warn",
        subtext=f"{fmt_int(s['tfd_total_hours_roundtrip'])} h/ano",
    )

st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)

tab_cnes, tab_rep, tab_tfd = st.tabs([
    "Saturação & Ociosidade (CNES × SIA)",
    "Barreira Geográfica & Demanda Reprimida",
    "Custo Logístico de TFD",
])

hub_rename = {
    "nome_municipio": "Polo",
    "regiao_intermediaria": "Região",
    "equipamentos_sus_uso": "Equip. CNES",
    "exames_realizados_destino": "Exames SIA (12m)",
    "exames_por_equipamento": "Exames / Equip.",
    "ocupacao_estimada_pct": "Ocupação Est. (%)",
    "pct_externos": "% Pac. Externos",
    "status_operacional": "Diagnóstico",
}

with tab_cnes:
    rec_cap = float(meta.get("recommended_capacity_per_unit", 4000.0))
    st.plotly_chart(build_hub_audit_scatter(hubs_df, rec_cap=rec_cap), width="stretch")

    status_filter = st.segmented_control(
        "Filtrar diagnóstico operacional",
        options=["Todos", "Saturados", "Subutilizados / Inoperantes", "Operação Regular"],
        default="Saturados",
        label_visibility="collapsed",
    )
    if status_filter == "Saturados":
        view_hubs = hubs_df[hubs_df["status_operacional"] == "Saturado (>115% Capacidade)"]
    elif status_filter == "Subutilizados / Inoperantes":
        view_hubs = hubs_df[
            hubs_df["status_operacional"].isin(
                ["Sem Produção SIA (Possível Inoperante)", "Subutilizado (<25% Mediana)"]
            )
        ].sort_values("exames_por_equipamento", ascending=True)
    elif status_filter == "Operação Regular":
        view_hubs = hubs_df[hubs_df["status_operacional"] == "Operação Regular"]
    else:
        view_hubs = hubs_df

    st.dataframe(
        view_hubs.drop(columns=["cod_ibge_6"]).rename(columns=hub_rename),
        width="stretch",
        height=360,
        hide_index=True,
    )

with tab_rep:
    st.plotly_chart(
        build_distance_vs_access_scatter(diag["df_mun_enriched"], state_rate=float(meta["state_rate_per_1000_hab"])),
        width="stretch",
    )
    render_section_heading(
        "Municípios com Maior Déficit Estimado de Exames",
        "Diferença entre a produção observada no SIA-SUS e o piso de equidade (70% da taxa estadual per capita).",
    )
    st.dataframe(
        repressed_df.head(30).drop(columns=["cod_ibge_6"]).rename(
            columns={
                "nome_municipio": "Município",
                "regiao_intermediaria": "Região",
                "populacao": "População",
                "dist_polo_atual_km": "Dist. (km)",
                "polo_atual_nome": "Polo + Próximo",
                "exames_realizados_origem": "Realizados (12m)",
                "demanda_hibrida": "Esperado (Piso)",
                "deficit_exames_reprimidos": "Déficit / Ano",
                "taxa_exames_1000_hab": "Ex./1k",
                "taxa_vs_estado_pct": "% Média RS",
            }
        ),
        width="stretch",
        height=380,
        hide_index=True,
    )

with tab_tfd:
    c_sl, _ = st.columns([1.8, 2.2])
    with c_sl:
        tfd_val = st.slider(
            "Premissa de custo de transporte sanitário (R$ / paciente-km)",
            min_value=0.30,
            max_value=3.00,
            value=tfd_cost_per_km,
            step=0.05,
        )
        st.session_state["tfd_cost_km_global"] = tfd_val

    render_section_heading(
        "Principais Corredores Intermunicipais de TFD (Ida e Volta / Ano)",
        f"Custo anual estadual recalculado com R$ {fmt_dec(tfd_val, 2)}/km: {fmt_brl_compact(s['tfd_total_km_roundtrip'] * tfd_val)}.",
    )
    tfd_tbl = diag["top_inter_flows_df"].head(30).copy()
    tfd_tbl["custo_tfd_est"] = (tfd_tbl["paciente_km_ida_volta"] * tfd_val).round(0)
    st.dataframe(
        tfd_tbl[
            ["origem_nome", "destino_nome", "qtd_aprovada", "distancia_km", "paciente_km_ida_volta", "custo_tfd_est"]
        ].rename(
            columns={
                "origem_nome": "Origem",
                "destino_nome": "Destino",
                "qtd_aprovada": "Viagens / Ano",
                "distancia_km": "Dist. (km)",
                "paciente_km_ida_volta": "Paciente-km / Ano",
                "custo_tfd_est": "Custo TFD Est. (R$)",
            }
        ),
        width="stretch",
        height=440,
        hide_index=True,
    )
