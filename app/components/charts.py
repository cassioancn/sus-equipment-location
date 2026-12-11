"""Minimalist editorial Plotly charts for SUS network diagnostics, bottleneck audits, and PO trade-offs."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go


BASE_LAYOUT = dict(
    template="plotly_dark",
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(12, 19, 34, 0.55)",
    font=dict(family="Inter, sans-serif", color="#cbd5e1", size=12),
    title_font=dict(family="Plus Jakarta Sans, Inter, sans-serif", size=14, color="#f1f5f9"),
    xaxis=dict(gridcolor="rgba(148, 163, 184, 0.09)", zerolinecolor="rgba(148, 163, 184, 0.16)"),
    yaxis=dict(gridcolor="rgba(148, 163, 184, 0.09)", zerolinecolor="rgba(148, 163, 184, 0.16)"),
    hoverlabel=dict(bgcolor="#0f172a", bordercolor="#334155", font_color="#f8fafc"),
)


def build_regional_multi_chart(regional_df: pd.DataFrame) -> go.Figure:
    """Clean horizontal bar + distance diamond chart across IBGE regions."""
    df = regional_df.sort_values("cobertura_pct", ascending=True).copy()

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            y=df["regiao_intermediaria"],
            x=df["cobertura_pct"],
            orientation="h",
            marker=dict(color="rgba(56, 189, 248, 0.78)", line=dict(width=0)),
            name="População no raio (%)",
            text=df["cobertura_pct"].map(lambda v: f"{v:.1f}%"),
            textposition="inside",
            insidetextfont=dict(color="#080d1a", weight="bold"),
            hovertemplate="<b>%{y}</b><br>Cobertura no raio: <b>%{x:.1f}%</b><extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            y=df["regiao_intermediaria"],
            x=df["dist_media_polo_km"],
            mode="markers+text",
            marker=dict(size=10, color="#fbbf24", symbol="diamond", line=dict(color="#080d1a", width=1)),
            text=df["dist_media_polo_km"].map(lambda v: f"{v:.0f} km"),
            textposition="middle right",
            textfont=dict(color="#fbbf24", size=11),
            name="Distância média (km)",
            hovertemplate="<b>%{y}</b><br>Distância média ao polo: <b>%{x:.1f} km</b><extra></extra>",
        )
    )
    fig.update_layout(
        **BASE_LAYOUT,
        title="Cobertura no Raio (%) e Distância Média (km) por Região IBGE",
        height=390,
        margin=dict(l=10, r=30, t=46, b=36),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1, bgcolor="rgba(0,0,0,0)"),
    )
    fig.update_xaxes(title="Percentual coberto (%) · Distância média (km)", range=[0, max(116, float(df["dist_media_polo_km"].max()) + 24)])
    fig.update_yaxes(title="", showgrid=False)
    return fig


def build_hub_audit_scatter(hubs_df: pd.DataFrame, rec_cap: float) -> go.Figure:
    """CNES vs. SIA-SUS operational audit: Saturated hubs vs. Underutilized / Phantom CNES units."""
    status_colors = {
        "Saturado (>115% Capacidade)": "#f43f5e",
        "Operação Regular": "#10b981",
        "Subutilizado (<25% Mediana)": "#f59e0b",
        "Sem Produção SIA (Possível Inoperante)": "#a78bfa",
    }
    df = hubs_df.copy()
    fig = px.scatter(
        df,
        x="equipamentos_sus_uso",
        y="exames_realizados_destino",
        color="status_operacional",
        color_discrete_map=status_colors,
        size=np.clip(df["exames_realizados_destino"], 500, 100000),
        size_max=34,
        hover_name="nome_municipio",
        hover_data={
            "regiao_intermediaria": True,
            "equipamentos_sus_uso": True,
            "exames_realizados_destino": ":,.0f",
            "exames_por_equipamento": ":,.0f",
            "ocupacao_estimada_pct": ":.1f",
            "pct_externos": ":.1f",
        },
        labels={
            "equipamentos_sus_uso": "Equipamentos SUS declarados em uso (CNES)",
            "exames_realizados_destino": "Exames aprovados no polo (SIA-SUS 12m)",
            "status_operacional": "",
        },
        title="Capacidade Declarada (CNES) vs. Produção Efetiva (SIA-SUS)",
    )
    max_x = max(1, int(df["equipamentos_sus_uso"].max()))
    xs = np.linspace(0, max_x, 50)
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=xs * rec_cap,
            mode="lines",
            line=dict(dash="dash", color="#64748b", width=1.4),
            name=f"Referência ({int(rec_cap):,}/unid.)".replace(",", "."),
        )
    )
    fig.update_layout(
        **BASE_LAYOUT,
        height=430,
        margin=dict(l=10, r=20, t=48, b=42),
        legend=dict(orientation="h", yanchor="bottom", y=-0.26, xanchor="center", x=0.5, bgcolor="rgba(0,0,0,0)"),
    )
    return fig


def build_distance_vs_access_scatter(df_mun: pd.DataFrame, state_rate: float) -> go.Figure:
    """Empirical proof of geographic barrier: Travel Distance vs. Realized Exams per 1,000 hab."""
    df = df_mun.copy()
    cap_y = float(np.percentile(df["taxa_exames_1000_hab"].fillna(0), 98)) * 1.15
    df["taxa_plot"] = df["taxa_exames_1000_hab"].fillna(0.0).clip(upper=max(cap_y, 10.0))
    fig = px.scatter(
        df,
        x="dist_polo_atual_km",
        y="taxa_plot",
        size="populacao",
        color="regiao_intermediaria",
        color_discrete_sequence=["#38bdf8", "#10b981", "#f59e0b", "#a78bfa", "#f43f5e", "#2dd4bf", "#fb923c", "#818cf8"],
        hover_name="nome_municipio",
        hover_data={
            "populacao": ":,",
            "dist_polo_atual_km": ":.1f",
            "taxa_exames_1000_hab": ":.1f",
            "taxa_plot": False,
        },
        labels={
            "dist_polo_atual_km": "Distância rodoviária ao polo SUS mais próximo (km)",
            "taxa_plot": "Taxa realizada (exames / 1.000 hab./ano)",
            "regiao_intermediaria": "Região IBGE",
        },
        title="Barreira Geográfica: Distância ao Polo vs. Taxa de Realização de Exames",
        size_max=32,
    )
    fig.add_hline(
        y=state_rate,
        line_dash="dash",
        line_color="#38bdf8",
        line_width=1.3,
        annotation_text=f"Média RS ({state_rate:.1f}/1k)",
        annotation_font_color="#7dd3fc",
        annotation_position="top right",
    )
    fig.add_hline(
        y=state_rate * 0.70,
        line_dash="dot",
        line_color="#f59e0b",
        line_width=1.3,
        annotation_text=f"Piso equidade 70% ({state_rate*0.7:.1f}/1k)",
        annotation_font_color="#fbbf24",
        annotation_position="bottom right",
    )
    fig.update_layout(
        **BASE_LAYOUT,
        height=420,
        margin=dict(l=10, r=20, t=48, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=-0.28, xanchor="center", x=0.5, bgcolor="rgba(0,0,0,0)"),
    )
    return fig


def build_distance_distribution_chart(
    baseline_alloc: pd.DataFrame,
    optimized_alloc: pd.DataFrame,
    radius_limit: float,
    metric: str = "km",
) -> go.Figure:
    """Population-weighted histogram comparing travel distance/time Before vs. After optimization."""
    col = "distancia_km" if metric == "km" else "tempo_min"
    unit = "km" if metric == "km" else "min"

    fig = go.Figure()
    fig.add_trace(
        go.Histogram(
            x=baseline_alloc[col],
            y=baseline_alloc["populacao"],
            histfunc="sum",
            nbinsx=28,
            name="Rede atual",
            marker_color="rgba(244, 63, 94, 0.45)",
        )
    )
    fig.add_trace(
        go.Histogram(
            x=optimized_alloc[col],
            y=optimized_alloc["populacao"],
            histfunc="sum",
            nbinsx=28,
            name="Rede otimizada (PO)",
            marker_color="rgba(16, 185, 129, 0.72)",
        )
    )
    fig.add_vline(
        x=radius_limit,
        line_dash="dash",
        line_color="#e2e8f0",
        line_width=1.3,
        annotation_text=f"Raio alvo ({radius_limit:.0f} {unit})",
        annotation_font_color="#e2e8f0",
        annotation_position="top right",
    )
    fig.update_layout(
        **BASE_LAYOUT,
        barmode="overlay",
        title=f"Distribuição da População por Deslocamento ({unit}): Antes vs. Depois",
        height=360,
        margin=dict(l=10, r=20, t=46, b=36),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1, bgcolor="rgba(0,0,0,0)"),
    )
    fig.update_xaxes(title=f"Deslocamento rodoviário ({unit})")
    fig.update_yaxes(title="População (habitantes)")
    return fig


def build_sensitivity_charts(
    df_sens_all: pd.DataFrame, capacitated: bool = True
) -> tuple[go.Figure, go.Figure, go.Figure]:
    """Build 3 clean trade-off charts: Distance curve, Coverage curve, and Marginal Gain per unit."""
    label_map = {
        "hybrid": "Equilibrado (Híbrido)",
        "p_median": "Eficiência (p-Mediana)",
        "mclp": "Equidade (MCLP)",
    }
    color_map = {
        "Equilibrado (Híbrido)": "#fbbf24",
        "Eficiência (p-Mediana)": "#38bdf8",
        "Equidade (MCLP)": "#10b981",
    }

    df = df_sens_all.copy()
    df["Estratégia"] = df["model_type"].map(label_map).fillna(df["model_type"])
    cov_col = "pop_covered_assigned_pct" if capacitated else "pop_covered_geo_pct"
    cov_label = "População atendida no raio (%)" if capacitated else "População coberta no raio (%)"

    fig_dist = px.line(
        df,
        x="p_new",
        y="avg_dist_km_demand",
        color="Estratégia",
        color_discrete_map=color_map,
        markers=True,
        title="Distância Média Ponderada por Orçamento (P)",
        labels={"p_new": "Novos equipamentos (P)", "avg_dist_km_demand": "Distância média (km)"},
    )
    fig_dist.update_traces(line=dict(width=2.4), marker=dict(size=7))
    fig_dist.update_layout(
        **BASE_LAYOUT,
        height=360,
        margin=dict(l=10, r=12, t=46, b=36),
        legend=dict(orientation="h", yanchor="bottom", y=-0.28, xanchor="center", x=0.5, bgcolor="rgba(0,0,0,0)"),
    )

    fig_cov = px.line(
        df,
        x="p_new",
        y=cov_col,
        color="Estratégia",
        color_discrete_map=color_map,
        markers=True,
        title="População Coberta no Raio Alvo por Orçamento (P)",
        labels={"p_new": "Novos equipamentos (P)", cov_col: cov_label},
    )
    fig_cov.update_traces(line=dict(width=2.4), marker=dict(size=7))
    fig_cov.update_layout(
        **BASE_LAYOUT,
        height=360,
        margin=dict(l=10, r=12, t=46, b=36),
        legend=dict(orientation="h", yanchor="bottom", y=-0.28, xanchor="center", x=0.5, bgcolor="rgba(0,0,0,0)"),
    )

    hyb = df[df["model_type"] == "hybrid"].sort_values("p_new").copy()
    hyb["marginal_km_saved_m"] = (-hyb["annual_patient_km_roundtrip"].diff() / 1e6).clip(lower=0.0)
    hyb_m = hyb[hyb["p_new"] > 0]

    fig_marg = px.bar(
        hyb_m,
        x="p_new",
        y="marginal_km_saved_m",
        text=hyb_m["marginal_km_saved_m"].map(lambda v: f"{v:.2f}M"),
        color="marginal_km_saved_m",
        color_continuous_scale=["#0c4a6e", "#0ea5e9", "#10b981"],
        title="Ganho Marginal por Equipamento Extra (Estratégia Equilibrada — Milhões km/ano evitados)",
        labels={"p_new": "Equipamento adicional (#P)", "marginal_km_saved_m": "Km evitados adicionais (M/ano)"},
    )
    fig_marg.update_traces(textposition="outside", textfont=dict(color="#e2e8f0"))
    fig_marg.update_layout(
        **BASE_LAYOUT,
        height=340,
        margin=dict(l=10, r=15, t=46, b=36),
        coloraxis_showscale=False,
    )
    return fig_dist, fig_cov, fig_marg


def build_municipality_flows_chart(flows_df: pd.DataFrame, title: str, name_col: str) -> go.Figure:
    """Clean horizontal bar chart of real patient travel destinations or incoming origins."""
    top = flows_df.head(10).iloc[::-1].copy()
    fig = px.bar(
        top,
        x="qtd_aprovada",
        y=name_col,
        orientation="h",
        color="distancia_km",
        color_continuous_scale=["#0284c7", "#f59e0b", "#f43f5e"],
        text=top.apply(lambda r: f"{int(r['qtd_aprovada']):,} ({r['distancia_km']:.0f} km)".replace(",", "."), axis=1),
        title=title,
        labels={"qtd_aprovada": "Exames aprovados (12 meses)", name_col: "", "distancia_km": "Distância (km)"},
    )
    fig.update_traces(textposition="outside", textfont=dict(color="#cbd5e1", size=11))
    fig.update_layout(**BASE_LAYOUT, height=350, margin=dict(l=10, r=60, t=46, b=34))
    fig.update_yaxes(showgrid=False)
    return fig
