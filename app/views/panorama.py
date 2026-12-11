"""Vista 1 — Panorama da Rede & Desigualdade Regional (As-Is)."""

from __future__ import annotations

import streamlit as st

from app.components.charts import build_regional_multi_chart
from app.components.maps import build_as_is_choropleth, build_real_flows_pydeck
from app.components.state import (
    fmt_dec,
    fmt_int,
    get_active_context,
    get_as_is_diagnostics,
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
    eyebrow=f"Panorama Territorial · Rio Grande do Sul ({meta['uf']})",
    title=ctx["equipment_label"],
    subtitle=(
        f"Diagnóstico da rede atual cruzando CNES ({meta['cnes_competence']}), "
        f"SIA-SUS 12 meses ({fmt_int(meta['total_realized_exams_12m'])} exames) e malha rodoviária real OSRM."
    ),
)

diag = get_as_is_diagnostics(ctx["uf"], ctx["equipment_key"], radius_limit, ctx["metric"])
s = diag["summary"]

# 4 clean, breathable KPI cards
c1, c2, c3, c4 = st.columns(4)
with c1:
    render_kpi_card(
        label="Equipamentos SUS em uso",
        value=fmt_int(s["equipamentos_sus_uso"]),
        pill_text=f"{s['n_polos_ativos']} polos",
        pill_tone="neutral",
        subtext=f"de {s['n_municipios']} municípios",
    )
with c2:
    real_avg = s["real_sia_avg_km"] if ctx["metric"] == "km" else s["real_sia_avg_min"]
    render_kpi_card(
        label="Deslocamento real (SIA-SUS)",
        value=f"{fmt_dec(real_avg)} {unit_lbl}",
        pill_text=f"{fmt_dec(s['intermunicipal_exams_pct'])}% fora",
        pill_tone="warn",
        subtext=f"{fmt_dec(s['real_sia_intermunicipal_avg_km'])} km intermunicipal",
    )
with c3:
    render_kpi_card(
        label=f"Cobertura geográfica (≤ {int(radius_limit)} {unit_lbl})",
        value=f"{fmt_dec(s['pop_coberta_pct'])}%",
        pill_text="No raio",
        pill_tone="pos" if s["pop_coberta_pct"] >= 90 else "warn",
        subtext=f"{fmt_int(s['pop_coberta'])} habitantes",
    )
with c4:
    render_kpi_card(
        label="População em deserto",
        value=fmt_int(s["pop_deserto"]),
        pill_text=f"{fmt_dec(s['pop_deserto_pct'])}%",
        pill_tone="neg" if s["pop_deserto_pct"] >= 5 else "neutral",
        subtext=f"{s['n_municipios_deserto']} municípios fora do raio",
    )

# Compact executive synthesis strip
render_executive_brief("Síntese Executiva", diag["executive_insights"])

# Clean tabs so only one major visual occupies focus at a time
tab_map, tab_reg, tab_des = st.tabs([
    "Mapa Territorial",
    "Desigualdade Regional",
    f"Desertos Críticos ({s['n_municipios_deserto']})",
])

with tab_map:
    ctrl_l, ctrl_r = st.columns([2.6, 1.4])
    with ctrl_l:
        layer = st.segmented_control(
            "Camada do mapa",
            options=["distance", "access_rate", "flows"],
            default="distance",
            format_func=lambda k: {
                "distance": "Desertos Assistenciais",
                "access_rate": "Acesso Real (SIA / 1k hab.)",
                "flows": "Fluxos 3D (Origem → Destino)",
            }[k],
            label_visibility="collapsed",
        )
        if not layer:
            layer = "distance"
    with ctrl_r:
        top_flows = (
            st.slider("Corredores exibidos", 30, 300, 120, step=10, label_visibility="collapsed")
            if layer == "flows"
            else 120
        )

    if layer == "distance":
        st.plotly_chart(
            build_as_is_choropleth(bundle.df_mun, bundle.geojson, radius_limit=radius_limit, metric=ctx["metric"], layer_mode="distance"),
            width="stretch",
        )
    elif layer == "access_rate":
        st.plotly_chart(
            build_as_is_choropleth(bundle.df_mun, bundle.geojson, radius_limit=radius_limit, metric=ctx["metric"], layer_mode="access_rate"),
            width="stretch",
        )
        st.caption(
            f"Média estadual: {fmt_dec(meta['state_rate_per_1000_hab'])} exames por 1.000 hab./ano. "
            "Áreas em vermelho indicam possível demanda reprimida."
        )
    else:
        st.pydeck_chart(build_real_flows_pydeck(bundle.df_fluxos, bundle.df_mun, top_n=top_flows), width="stretch")
        st.caption("Arcos laranja = município de residência (PA_MUNPCN) · Ciano = polo de atendimento (PA_UFMUN).")

with tab_reg:
    render_section_heading(
        "Assimetria por Região Intermediária (IBGE)",
        "Comparação direta entre cobertura populacional dentro do raio alvo e distância rodoviária média.",
    )
    st.plotly_chart(build_regional_multi_chart(diag["regional_df"]), width="stretch")
    st.dataframe(
        diag["regional_df"].rename(
            columns={
                "regiao_intermediaria": "Região IBGE",
                "municipios": "Municípios",
                "populacao": "População",
                "equipamentos_sus": "Equip. SUS",
                "polos_ativos": "Polos",
                "equip_por_100k_hab": "Equip./100k",
                "exames_por_1000_hab": "Exames/1k",
                "cobertura_pct": "Cobertura (%)",
                "dist_media_polo_km": "Dist. Média (km)",
                "tempo_medio_polo_min": "Tempo Médio (min)",
            }
        ),
        width="stretch",
        hide_index=True,
    )

with tab_des:
    render_section_heading(
        f"Municípios Prioritários Fora do Raio (> {int(radius_limit)} {unit_lbl})",
        "Ordenados pelo índice de severidade (População × Deslocamento até o polo ativo mais próximo).",
    )
    deserts_df = diag["top_deserts_df"]
    if deserts_df.empty:
        st.success(f"Todos os municípios estão dentro do raio alvo de {int(radius_limit)} {unit_lbl}.")
    else:
        st.dataframe(
            deserts_df.drop(columns=["cod_ibge_6"]).rename(
                columns={
                    "nome_municipio": "Município",
                    "regiao_intermediaria": "Região",
                    "populacao": "População",
                    "polo_atual_nome": "Polo + Próximo",
                    "dist_polo_atual_km": "Dist. (km)",
                    "tempo_polo_atual_min": "Tempo (min)",
                    "taxa_exames_1000_hab": "Exames/1k",
                    "elegivel_infra": "Infra CNES",
                }
            ),
            width="stretch",
            height=460,
            hide_index=True,
        )
