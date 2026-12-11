"""High-contrast geospatial visualization components (Plotly Choropleth + Scatter & PyDeck ArcLayer)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk


def build_as_is_choropleth(
    df_mun: pd.DataFrame,
    geojson: dict[str, Any],
    radius_limit: float = 60.0,
    metric: str = "km",
    layer_mode: str = "distance",
) -> go.Figure:
    """High-contrast Plotly choropleth:
    - layer_mode='distance': travel distance/time to nearest active SUS hub
    - layer_mode='access_rate': realized SIA exams per 1,000 inhabitants (reveals repressed demand)
    """
    df = df_mun.copy()
    fig = go.Figure()

    if layer_mode == "access_rate":
        z_vals = df["taxa_exames_1000_hab"].fillna(0.0)
        z_max = max(float(np.percentile(z_vals, 96)), 10.0)
        colorscale = [
            [0.0, "#7f1d1d"],
            [0.25, "#dc2626"],
            [0.50, "#f59e0b"],
            [0.75, "#38bdf8"],
            [1.0, "#10b981"],
        ]
        cb_title = "Exames SIA<br>/ 1k hab."
        z_min = 0.0
    else:
        col = "dist_polo_atual_km" if metric == "km" else "tempo_polo_atual_min"
        unit = "km" if metric == "km" else "min"
        z_vals = df[col].fillna(0.0)
        z_max = max(radius_limit * 2.2, float(np.percentile(z_vals, 98)))
        p_ok = min(max(radius_limit / z_max, 0.15), 0.55)
        p_warn = min(p_ok + 0.12, 0.72)
        colorscale = [
            [0.0, "#065f46"],
            [p_ok, "#10b981"],
            [p_warn, "#f59e0b"],
            [0.86, "#ea580c"],
            [1.0, "#991b1b"],
        ]
        cb_title = f"Acesso atual<br>({unit})"
        z_min = 0.0

    fig.add_trace(
        go.Choroplethmap(
            geojson=geojson,
            locations=df["cod_ibge_7"],
            featureidkey="properties.codarea",
            z=z_vals,
            zmin=z_min,
            zmax=z_max,
            colorscale=colorscale,
            marker_opacity=0.84,
            marker_line_width=0.5,
            marker_line_color="rgba(15, 23, 42, 0.65)",
            colorbar=dict(
                title=dict(text=cb_title, font=dict(color="#f8fafc")),
                tickfont=dict(color="#cbd5e1"),
                thickness=14,
                len=0.72,
                bgcolor="rgba(15,23,42,0.75)",
            ),
            customdata=np.stack(
                [
                    df["nome_municipio"],
                    df["regiao_intermediaria"],
                    df["populacao"],
                    df["polo_atual_nome"],
                    df["dist_polo_atual_km"],
                    df["tempo_polo_atual_min"],
                    df["equipamentos_sus_uso"],
                    df["taxa_exames_1000_hab"].fillna(0),
                ],
                axis=-1,
            ),
            hovertemplate=(
                "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                "População: %{customdata[2]:,.0f} hab.<br>"
                "Equipamentos SUS em uso: <b>%{customdata[6]}</b><br>"
                "Polo mais próximo: %{customdata[3]}<br>"
                "Acesso rodoviário: <b>%{customdata[4]:.1f} km</b> (%{customdata[5]:.0f} min)<br>"
                "Taxa real SIA: <b>%{customdata[7]:.1f}</b> exames / 1.000 hab."
                "<extra></extra>"
            ),
            name="Municípios",
        )
    )

    hubs = df[df["equipamentos_sus_uso"] > 0].copy()
    sizes = np.clip(7 + np.sqrt(hubs["equipamentos_sus_uso"]) * 4.2, 7, 26)
    fig.add_trace(
        go.Scattermap(
            lat=hubs["lat"],
            lon=hubs["lon"],
            mode="markers",
            marker=dict(size=sizes, color="#38bdf8", opacity=0.95),
            customdata=np.stack(
                [
                    hubs["nome_municipio"],
                    hubs["equipamentos_sus_uso"],
                    hubs["exames_realizados_destino"],
                ],
                axis=-1,
            ),
            hovertemplate=(
                "<b>Polo SUS Ativo: %{customdata[0]}</b><br>"
                "Equipamentos SUS em uso: <b>%{customdata[1]}</b><br>"
                "Exames realizados (12m): <b>%{customdata[2]:,.0f}</b>"
                "<extra></extra>"
            ),
            name="Polos SUS atuais",
        )
    )

    fig.update_layout(
        map=dict(
            style="carto-darkmatter",
            center=dict(lat=float(df["lat"].mean()), lon=float(df["lon"].mean())),
            zoom=5.75,
        ),
        margin=dict(l=0, r=0, t=0, b=0),
        height=520,
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif"),
        hoverlabel=dict(bgcolor="#0f172a", bordercolor="#334155", font_color="#f8fafc"),
        legend=dict(
            yanchor="top",
            y=0.98,
            xanchor="left",
            x=0.01,
            bgcolor="rgba(11, 18, 32, 0.88)",
            bordercolor="rgba(148, 163, 184, 0.18)",
            borderwidth=1,
            font=dict(color="#f1f5f9", size=11),
        ),
    )
    return fig


def build_real_flows_pydeck(
    df_fluxos: pd.DataFrame,
    df_mun: pd.DataFrame,
    top_n: int = 120,
    min_dist_km: float = 20.0,
) -> pdk.Deck:
    """High-contrast 3D PyDeck ArcLayer visualizing real observed SIA-SUS patient travel flows."""
    inter = (
        df_fluxos[(df_fluxos["fluxo_intermunicipal"]) & (df_fluxos["distancia_km"] >= min_dist_km)]
        .sort_values("paciente_km_ida_volta", ascending=False)
        .head(top_n)
        .copy()
    )

    if len(inter) > 0:
        max_q = float(inter["qtd_aprovada"].max())
        inter["width"] = 1.4 + 6.5 * (inter["qtd_aprovada"] / max(max_q, 1.0))
        inter["dist_fmt"] = inter["distancia_km"].round(1)
        inter["qtd_fmt"] = inter["qtd_aprovada"].astype(int)

    hubs = df_mun[df_mun["equipamentos_sus_uso"] > 0].copy()
    hubs["radius"] = 3500 + np.sqrt(hubs["equipamentos_sus_uso"]) * 3600

    arc_layer = pdk.Layer(
        "ArcLayer",
        data=inter,
        get_source_position="[origem_lon, origem_lat]",
        get_target_position="[destino_lon, destino_lat]",
        get_source_color=[249, 115, 22, 195],   # Bright amber/coral: patient origin
        get_target_color=[56, 189, 248, 225],   # Bright cyan: destination hub
        get_width="width",
        auto_highlight=True,
        pickable=True,
    )

    hub_layer = pdk.Layer(
        "ScatterplotLayer",
        data=hubs,
        get_position="[lon, lat]",
        get_fill_color=[56, 189, 248, 175],
        get_radius="radius",
        pickable=False,
    )

    view_state = pdk.ViewState(
        latitude=float(df_mun["lat"].mean()),
        longitude=float(df_mun["lon"].mean()),
        zoom=5.7,
        pitch=40,
        bearing=0,
    )

    tooltip = {
        "html": (
            "<b>{origem_nome} → {destino_nome}</b><br/>"
            "Exames (12m): <b>{qtd_fmt}</b><br/>"
            "Distância rodoviária: <b>{dist_fmt} km</b>"
        ),
        "style": {"backgroundColor": "#0f172a", "color": "#f8fafc", "fontSize": "12px"},
    }

    return pdk.Deck(
        layers=[hub_layer, arc_layer],
        initial_view_state=view_state,
        map_style="https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
        tooltip=tooltip,
    )


def build_optimized_comparison_map(
    df_mun: pd.DataFrame,
    geojson: dict[str, Any],
    baseline_alloc: pd.DataFrame,
    optimized_alloc: pd.DataFrame,
    radius_limit: float,
    metric: str = "km",
    map_mode: str = "gain",
) -> go.Figure:
    """High-contrast Before vs. After optimization map.
    - map_mode='gain': highlights EVERY municipality with reduced travel distance/time + new/expanded hubs
    - map_mode='coverage': highlights newly covered vs. already covered vs. still outside radius
    """
    df = df_mun[["cod_ibge_7", "cod_ibge_6", "nome_municipio", "lat", "lon", "populacao"]].copy()
    col_val = "distancia_km" if metric == "km" else "tempo_min"
    unit_lbl = "km" if metric == "km" else "min"

    df["antes_val"] = baseline_alloc[col_val].to_numpy()
    df["depois_val"] = optimized_alloc[col_val].to_numpy()
    df["ganho"] = (df["antes_val"] - df["depois_val"]).clip(lower=0.0)
    df["existentes"] = optimized_alloc["equipamentos_existentes"].to_numpy()
    df["novos"] = optimized_alloc["novos_equipamentos"].to_numpy()
    df["polo_depois_ibge"] = optimized_alloc["polo_destino_ibge_6"].to_numpy()
    df["polo_depois_nome"] = optimized_alloc["polo_destino_nome"].to_numpy()

    antes_cov = df["antes_val"] <= radius_limit + 1e-6
    depois_cov = df["depois_val"] <= radius_limit + 1e-6

    fig = go.Figure()

    if map_mode == "gain":
        # Continuous gain map so expansions that relieve saturated hubs are immediately visible!
        max_gain = max(25.0, float(np.percentile(df["ganho"], 99)))
        status_label = np.where(
            depois_cov & (~antes_cov),
            "Recém-coberto no raio (Ganho PO)",
            np.where(
                df["ganho"] >= 2.0,
                "Beneficiado com menor deslocamento",
                np.where(depois_cov, "Mantido dentro do raio", "Ainda fora do raio alvo"),
            ),
        )
        df["status_label"] = status_label
        fig.add_trace(
            go.Choroplethmap(
                geojson=geojson,
                locations=df["cod_ibge_7"],
                featureidkey="properties.codarea",
                z=df["ganho"],
                zmin=0.0,
                zmax=max_gain,
                colorscale=[
                    [0.0, "#1e293b"],
                    [0.08, "#0e7490"],
                    [0.35, "#10b981"],
                    [0.75, "#34d399"],
                    [1.0, "#fde047"],
                ],
                marker_opacity=0.84,
                marker_line_width=0.45,
                marker_line_color="rgba(148, 163, 184, 0.35)",
                colorbar=dict(
                    title=dict(text=f"Ganho<br>({unit_lbl})", font=dict(color="#f8fafc")),
                    tickfont=dict(color="#cbd5e1"),
                    thickness=14,
                    len=0.72,
                    bgcolor="rgba(15,23,42,0.75)",
                ),
                customdata=np.stack(
                    [
                        df["nome_municipio"],
                        df["status_label"],
                        df["populacao"],
                        df["antes_val"],
                        df["depois_val"],
                        df["ganho"],
                        df["polo_depois_nome"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>%{customdata[0]}</b> — %{customdata[1]}<br>"
                    "População: %{customdata[2]:,.0f} hab.<br>"
                    f"Antes: %{{customdata[3]:.1f}} {unit_lbl} → Depois: <b>%{{customdata[4]:.1f}} {unit_lbl}</b><br>"
                    f"Economia: <b>-%{{customdata[5]:.1f}} {unit_lbl}</b><br>"
                    "Polo alocado: %{customdata[6]}"
                    "<extra></extra>"
                ),
                name="Redução de deslocamento",
            )
        )
    else:
        status_code = np.where(depois_cov & (~antes_cov), 2, np.where(antes_cov, 1, 0))
        df["status_label"] = np.where(
            status_code == 2,
            "Recém-coberto (Ganho PO)",
            np.where(status_code == 1, "Já coberto na rede atual", "Ainda fora do raio alvo"),
        )
        fig.add_trace(
            go.Choroplethmap(
                geojson=geojson,
                locations=df["cod_ibge_7"],
                featureidkey="properties.codarea",
                z=status_code,
                zmin=0,
                zmax=2,
                colorscale=[
                    [0.0, "#991b1b"],
                    [0.49, "#991b1b"],
                    [0.50, "#1e3a5f"],
                    [0.99, "#1e3a5f"],
                    [1.0, "#10b981"],
                ],
                showscale=False,
                marker_opacity=0.84,
                marker_line_width=0.45,
                marker_line_color="rgba(148, 163, 184, 0.35)",
                customdata=np.stack(
                    [
                        df["nome_municipio"],
                        df["status_label"],
                        df["populacao"],
                        df["antes_val"],
                        df["depois_val"],
                        df["ganho"],
                        df["polo_depois_nome"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>%{customdata[0]}</b> — %{customdata[1]}<br>"
                    "População: %{customdata[2]:,.0f} hab.<br>"
                    f"Antes: %{{customdata[3]:.1f}} {unit_lbl} → Depois: <b>%{{customdata[4]:.1f}} {unit_lbl}</b><br>"
                    f"Economia: <b>-%{{customdata[5]:.1f}} {unit_lbl}</b><br>"
                    "Polo alocado: %{customdata[6]}"
                    "<extra></extra>"
                ),
                name="Status de Cobertura",
            )
        )

    # Relocation lines to hubs receiving new equipment
    all_selected = df[df["novos"] > 0].copy()
    sel_codes = set(all_selected["cod_ibge_6"].tolist())
    coord_lookup = df.set_index("cod_ibge_6")[["lat", "lon"]].to_dict("index")

    reassigned = df[
        (df["polo_depois_ibge"].isin(sel_codes)) & (df["cod_ibge_6"] != df["polo_depois_ibge"])
    ]
    if len(reassigned) > 0:
        line_lats: list[float | None] = []
        line_lons: list[float | None] = []
        for _, row in reassigned.iterrows():
            dst = coord_lookup.get(row["polo_depois_ibge"])
            if dst:
                line_lats.extend([row["lat"], dst["lat"], None])
                line_lons.extend([row["lon"], dst["lon"], None])
        fig.add_trace(
            go.Scattermap(
                lat=line_lats,
                lon=line_lons,
                mode="lines",
                line=dict(width=1.6, color="rgba(52, 211, 153, 0.65)"),
                hoverinfo="skip",
                name="Municípios realocados p/ polos selecionados",
            )
        )

    # Existing hubs without new units
    exist_only = df[(df["existentes"] > 0) & (df["novos"] == 0)]
    if len(exist_only) > 0:
        fig.add_trace(
            go.Scattermap(
                lat=exist_only["lat"],
                lon=exist_only["lon"],
                mode="markers",
                marker=dict(size=6, color="#60a5fa", opacity=0.72),
                text=exist_only["nome_municipio"],
                hovertemplate="<b>Polo existente: %{text}</b><extra></extra>",
                name="Polos SUS existentes",
            )
        )

    # Split selected hubs into Brand-New Regional Hubs (Emerald) vs. Capacity Expansions (Amber)
    brand_new = all_selected[all_selected["existentes"] == 0]
    expansions = all_selected[all_selected["existentes"] > 0]

    if len(brand_new) > 0:
        fig.add_trace(
            go.Scattermap(
                lat=brand_new["lat"],
                lon=brand_new["lon"],
                mode="markers+text",
                marker=dict(size=18, color="#10b981", opacity=0.98),
                text=brand_new.apply(lambda r: f"+{int(r['novos'])} {r['nome_municipio']}", axis=1),
                textposition="top center",
                textfont=dict(size=11, color="#ecfdf5"),
                customdata=np.stack(
                    [brand_new["nome_municipio"], brand_new["novos"], brand_new["populacao"]],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>NOVO POLO REGIONAL: %{customdata[0]}</b><br>"
                    "Novos equipamentos: <b>+%{customdata[1]}</b> (era 0)<br>"
                    "População local: %{customdata[2]:,.0f} hab."
                    "<extra></extra>"
                ),
                name="Novo Polo Regional (PO)",
            )
        )

    if len(expansions) > 0:
        fig.add_trace(
            go.Scattermap(
                lat=expansions["lat"],
                lon=expansions["lon"],
                mode="markers+text",
                marker=dict(size=18, color="#f59e0b", opacity=0.98),
                text=expansions.apply(lambda r: f"+{int(r['novos'])} {r['nome_municipio']}", axis=1),
                textposition="bottom center",
                textfont=dict(size=11, color="#fef3c7"),
                customdata=np.stack(
                    [expansions["nome_municipio"], expansions["novos"], expansions["existentes"], expansions["populacao"]],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>REFORÇO DE CAPACIDADE: %{customdata[0]}</b><br>"
                    "Expansão: %{customdata[2]} → <b>+%{customdata[1]}</b> novos<br>"
                    "População local: %{customdata[3]:,.0f} hab."
                    "<extra></extra>"
                ),
                name="Reforço em Polo Existente (PO)",
            )
        )

    fig.update_layout(
        map=dict(
            style="carto-darkmatter",
            center=dict(lat=float(df["lat"].mean()), lon=float(df["lon"].mean())),
            zoom=5.75,
        ),
        margin=dict(l=0, r=0, t=0, b=0),
        height=540,
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif"),
        hoverlabel=dict(bgcolor="#0f172a", bordercolor="#334155", font_color="#f8fafc"),
        legend=dict(
            yanchor="top",
            y=0.98,
            xanchor="left",
            x=0.01,
            bgcolor="rgba(11, 18, 32, 0.88)",
            bordercolor="rgba(148, 163, 184, 0.18)",
            borderwidth=1,
            font=dict(color="#f1f5f9", size=11),
        ),
    )
    return fig
