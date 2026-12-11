"""Vista 5 — Raio-X Municipal (Diagnóstico Individual para os 497 Municípios do RS)."""

from __future__ import annotations

import streamlit as st

from app.components.charts import build_municipality_flows_chart
from app.components.state import (
    fmt_dec,
    fmt_int,
    get_active_context,
    get_as_is_diagnostics,
    run_cached_optimization,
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
    eyebrow=f"Diagnóstico Local · {meta['n_municipalities']} Municípios ({meta['uf']})",
    title=f"Raio-X Municipal — {ctx['equipment_label']}",
    subtitle="Consulte qualquer município para inspecionar a oferta local (CNES), os fluxos reais de pacientes (SIA-SUS) e o ganho estimado com a otimização.",
)

diag = get_as_is_diagnostics(ctx["uf"], ctx["equipment_key"], radius_limit, ctx["metric"])
df_mun = diag["df_mun_enriched"].sort_values("nome_municipio").reset_index(drop=True)

col_sel1, col_sel2 = st.columns([2.2, 1.5])
with col_sel1:
    mun_names = df_mun["nome_municipio"].tolist()
    default_idx = mun_names.index("Esteio") if "Esteio" in mun_names else 0
    selected_name = st.selectbox("Município analisado", options=mun_names, index=default_idx)
with col_sel2:
    sim_p = st.slider("Cenário de otimização estadual (P novos equipamentos)", 1, 15, 5, step=1)

row = df_mun[df_mun["nome_municipio"] == selected_name].iloc[0]
ibge6 = str(row["cod_ibge_6"])
state_rate = float(meta["state_rate_per_1000_hab"])
local_rate = float(row["taxa_exames_1000_hab"] or 0.0)
rate_diff_pct = (local_rate - state_rate) / max(state_rate, 1e-6) * 100.0
dist_val = float(row["dist_polo_atual_km"])
time_val = float(row["tempo_polo_atual_min"])
metric_val = dist_val if ctx["metric"] == "km" else time_val
in_radius = metric_val <= radius_limit

# 4 refined municipal KPI cards
k1, k2, k3, k4 = st.columns(4)
with k1:
    render_kpi_card(
        label="População (Censo 2022)",
        value=fmt_int(row["populacao"]),
        pill_text=str(row["regiao_intermediaria"]),
        pill_tone="neutral",
    )
with k2:
    is_elig = bool(row["elegivel_infra"])
    render_kpi_card(
        label="Parque instalado (CNES)",
        value=f"{fmt_int(row['equipamentos_sus_uso'])} SUS",
        pill_text="Infra elegível" if is_elig else "Sem infra CNES",
        pill_tone="pos" if is_elig else "warn",
        subtext=f"{fmt_int(row['equipamentos_nao_sus_uso'])} privados",
    )
with k3:
    render_kpi_card(
        label="Polo SUS mais próximo",
        value=f"{fmt_dec(dist_val)} km",
        pill_text=f"{fmt_dec(time_val, 0)} min",
        pill_tone="pos" if in_radius else "neg",
        subtext=f"{row['polo_atual_nome']}",
    )
with k4:
    rate_tone = "pos" if rate_diff_pct >= -10 else ("warn" if rate_diff_pct >= -30 else "neg")
    render_kpi_card(
        label="Acesso real (SIA-SUS)",
        value=f"{fmt_dec(local_rate)} /1k",
        pill_text=f"{rate_diff_pct:+.1f}% vs RS",
        pill_tone=rate_tone,
        subtext=f"Déficit: {fmt_int(row['deficit_exames_reprimidos'])} ex./ano",
    )

st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)

tab_flows, tab_impact = st.tabs([
    "Fluxos Reais (SIA-SUS 12m)",
    f"Impacto da Otimização (P = {sim_p})",
])

with tab_flows:
    out_flows = bundle.df_fluxos[bundle.df_fluxos["origem_ibge_6"] == ibge6].sort_values("qtd_aprovada", ascending=False)
    in_flows = bundle.df_fluxos[
        (bundle.df_fluxos["destino_ibge_6"] == ibge6) & (bundle.df_fluxos["fluxo_intermunicipal"])
    ].sort_values("qtd_aprovada", ascending=False)

    col_f1, col_f2 = st.columns(2)
    with col_f1:
        render_section_heading(
            f"Destinos dos moradores de {selected_name}",
            "Municípios onde residentes efetivamente realizaram exames nos últimos 12 meses.",
        )
        if out_flows.empty:
            st.info("Nenhum exame ambulatorial registrado para residentes deste município na janela de 12 meses.")
        else:
            st.plotly_chart(
                build_municipality_flows_chart(
                    out_flows,
                    title=f"Para onde viajam residentes de {selected_name}",
                    name_col="destino_nome",
                ),
                width="stretch",
            )
            with st.expander("Ver tabela completa de destinos"):
                st.dataframe(
                    out_flows[["destino_nome", "qtd_aprovada", "distancia_km", "tempo_min", "paciente_km_ida_volta"]]
                    .head(15)
                    .rename(
                        columns={
                            "destino_nome": "Município Destino",
                            "qtd_aprovada": "Exames (12m)",
                            "distancia_km": "Dist. (km)",
                            "tempo_min": "Tempo (min)",
                            "paciente_km_ida_volta": "Pac-km Ida/Volta",
                        }
                    ),
                    width="stretch",
                    hide_index=True,
                )

    with col_f2:
        render_section_heading(
            f"Pacientes externos atendidos em {selected_name}",
            "Municípios de origem que enviam pacientes intermunicipais para este polo.",
        )
        if in_flows.empty:
            st.info(f"{selected_name} não recebeu fluxos intermunicipais de outros municípios neste equipamento.")
        else:
            st.plotly_chart(
                build_municipality_flows_chart(
                    in_flows,
                    title=f"Origem dos pacientes externos recebidos em {selected_name}",
                    name_col="origem_nome",
                ),
                width="stretch",
            )
            with st.expander("Ver tabela completa de origens"):
                st.dataframe(
                    in_flows[["origem_nome", "qtd_aprovada", "distancia_km", "tempo_min", "paciente_km_ida_volta"]]
                    .head(15)
                    .rename(
                        columns={
                            "origem_nome": "Município Origem",
                            "qtd_aprovada": "Exames (12m)",
                            "distancia_km": "Dist. (km)",
                            "tempo_min": "Tempo (min)",
                            "paciente_km_ida_volta": "Pac-km Ida/Volta",
                        }
                    ),
                    width="stretch",
                    hide_index=True,
                )

with tab_impact:
    default_cap = float(meta.get("recommended_capacity_per_unit", 4400))
    res_b, res_o, _ = run_cached_optimization(
        uf=ctx["uf"],
        equipment_key=ctx["equipment_key"],
        model_type="hybrid",
        p_new=sim_p,
        metric=ctx["metric"],
        radius_limit=radius_limit,
        demand_mode="hibrida",
        eligibility_mode="infra_cnes",
        min_population=15000,
        capacitated=True,
        capacity_per_unit=default_cap,
        allow_expansion_at_existing=True,
        max_new_per_municipality=2,
        hybrid_equity_weight=0.5,
    )

    b_row = res_b.allocations_df[res_b.allocations_df["cod_ibge_6"] == ibge6].iloc[0]
    o_row = res_o.allocations_df[res_o.allocations_df["cod_ibge_6"] == ibge6].iloc[0]

    delta_km = float(o_row["distancia_km"] - b_row["distancia_km"])
    delta_min = float(o_row["tempo_min"] - b_row["tempo_min"])
    new_units_city = int(o_row["novos_equipamentos"])
    total_units_city = int(o_row["total_equipamentos"])

    ic1, ic2, ic3, ic4 = st.columns(4)
    with ic1:
        changed_hub = str(o_row["polo_destino_nome"]) != str(b_row["polo_destino_nome"])
        render_kpi_card(
            label="Polo alocado (otimizado)",
            value=str(o_row["polo_destino_nome"]),
            pill_text="Novo polo" if changed_hub else "Mantido",
            pill_tone="pos" if changed_hub else "neutral",
            subtext=f"Antes: {b_row['polo_destino_nome']}",
        )
    with ic2:
        render_kpi_card(
            label="Distância alocada",
            value=f"{fmt_dec(o_row['distancia_km'])} km",
            pill_text=f"{delta_km:+.1f} km",
            pill_tone="pos" if delta_km < -0.5 else ("neg" if delta_km > 0.5 else "neutral"),
            subtext=f"Antes: {fmt_dec(b_row['distancia_km'])} km",
        )
    with ic3:
        render_kpi_card(
            label="Tempo de viagem",
            value=f"{fmt_dec(o_row['tempo_min'])} min",
            pill_text=f"{delta_min:+.1f} min",
            pill_tone="pos" if delta_min < -0.5 else ("neg" if delta_min > 0.5 else "neutral"),
            subtext=f"Antes: {fmt_dec(b_row['tempo_min'])} min",
        )
    with ic4:
        render_kpi_card(
            label="Equipamentos na cidade",
            value=f"+{new_units_city} novo(s)",
            pill_text=f"Total: {total_units_city}",
            pill_tone="pos" if new_units_city > 0 else "neutral",
            subtext="Alocação direta (Híbrido)",
        )

    bullets: list[str] = []
    if new_units_city > 0:
        bullets.append(
            f"**{selected_name}** foi selecionado pelo otimizador para receber **+{new_units_city} equipamento(s)**, "
            f"passando a operar com **{total_units_city} unidade(s) SUS**."
        )
    elif delta_km < -1.0:
        bullets.append(
            f"Mesmo sem receber máquina própria, **{selected_name}** é redirecionado de **{b_row['polo_destino_nome']}** "
            f"para **{o_row['polo_destino_nome']}**, economizando **{fmt_dec(-delta_km)} km** ({fmt_dec(-delta_min)} min) por viagem."
        )
    else:
        bullets.append(
            f"No cenário com P = {sim_p} novos equipamentos no estado, **{selected_name}** mantém atendimento em **{o_row['polo_destino_nome']}** "
            f"a **{fmt_dec(o_row['distancia_km'])} km** ({'dentro' if bool(o_row['coberto_no_raio']) else 'fora'} do raio alvo de {int(radius_limit)} {unit_lbl})."
        )
    render_executive_brief(f"Síntese para {selected_name} (Estratégia Equilibrada, P = {sim_p})", bullets)
