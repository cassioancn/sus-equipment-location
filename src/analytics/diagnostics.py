"""Gold data loader, deep As-Is network diagnostics, TFD & repressed demand analysis, and MILP bridge."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd

from src.config import DATA_GOLD, DEFAULT_EQUIPMENT, DEFAULT_UF, EQUIPMENT_PROFILES
from src.optimization.models import OptimizationProblemData

DemandMode = Literal["hibrida", "populacional", "realizada"]
EligibilityMode = Literal["infra_cnes", "pop_minima", "todos"]


@dataclass
class GoldBundle:
    uf: str
    equipment_key: str
    df_mun: pd.DataFrame
    df_fluxos: pd.DataFrame
    dist_km: np.ndarray
    time_min: np.ndarray
    geojson: dict[str, Any]
    metadata: dict[str, Any]


def list_available_equipments(uf: str = DEFAULT_UF) -> list[str]:
    """Return equipment keys whose Gold artifacts exist locally for the given UF."""
    uf = uf.upper()
    avail = []
    for key in EQUIPMENT_PROFILES:
        if (DATA_GOLD / f"gold_municipios_{uf}_{key}.parquet").exists():
            avail.append(key)
    return avail or [DEFAULT_EQUIPMENT]


def load_gold_bundle(
    uf: str = DEFAULT_UF,
    equipment_key: str = DEFAULT_EQUIPMENT,
) -> GoldBundle:
    """Load all self-contained Gold layer artifacts for analytics, optimization, and Streamlit."""
    uf = uf.upper()
    mun_path = DATA_GOLD / f"gold_municipios_{uf}_{equipment_key}.parquet"
    flux_path = DATA_GOLD / f"gold_fluxos_reais_{uf}_{equipment_key}.parquet"
    mat_path = DATA_GOLD / f"gold_matrix_{uf}.parquet"
    geo_path = DATA_GOLD / f"gold_malha_{uf}.geojson"
    meta_path = DATA_GOLD / f"gold_metadata_{uf}_{equipment_key}.json"

    df_mun = pd.read_parquet(mun_path).sort_values("cod_ibge_6").reset_index(drop=True)
    df_fluxos = pd.read_parquet(flux_path)
    df_mat = pd.read_parquet(mat_path)
    geojson = json.loads(geo_path.read_text(encoding="utf-8"))
    metadata = json.loads(meta_path.read_text(encoding="utf-8"))

    codes = df_mun["cod_ibge_6"].astype(str).tolist()
    n = len(codes)
    code_to_idx = {c: idx for idx, c in enumerate(codes)}

    orig_idx = df_mat["origem_ibge_6"].astype(str).map(code_to_idx).to_numpy()
    dest_idx = df_mat["destino_ibge_6"].astype(str).map(code_to_idx).to_numpy()
    valid = (~pd.isna(orig_idx)) & (~pd.isna(dest_idx))
    orig_i = orig_idx[valid].astype(int)
    dest_i = dest_idx[valid].astype(int)

    dist_km = np.zeros((n, n), dtype=np.float64)
    time_min = np.zeros((n, n), dtype=np.float64)
    dist_km[orig_i, dest_i] = df_mat.loc[valid, "distancia_km"].to_numpy(dtype=np.float64)
    time_min[orig_i, dest_i] = df_mat.loc[valid, "tempo_min"].to_numpy(dtype=np.float64)

    return GoldBundle(
        uf=uf,
        equipment_key=equipment_key,
        df_mun=df_mun,
        df_fluxos=df_fluxos,
        dist_km=dist_km,
        time_min=time_min,
        geojson=geojson,
        metadata=metadata,
    )


def build_problem_data(
    bundle: GoldBundle,
    demand_mode: DemandMode = "hibrida",
    eligibility_mode: EligibilityMode = "infra_cnes",
    min_population: int = 15000,
) -> OptimizationProblemData:
    """Convert a GoldBundle + user modeling choices into an OptimizationProblemData instance."""
    df = bundle.df_mun

    if demand_mode == "hibrida":
        demand = df["demanda_hibrida"].to_numpy(dtype=np.float64)
    elif demand_mode == "populacional":
        demand = df["demanda_populacional"].to_numpy(dtype=np.float64)
    elif demand_mode == "realizada":
        demand = np.maximum(df["exames_realizados_origem"].to_numpy(dtype=np.float64), 1.0)
    else:
        raise ValueError(f"Unknown demand_mode: {demand_mode}")

    if eligibility_mode == "infra_cnes":
        eligible = df["elegivel_infra"].to_numpy(dtype=bool)
    elif eligibility_mode == "pop_minima":
        eligible = (df["populacao"].to_numpy() >= min_population) | (
            df["equipamentos_sus_uso"].to_numpy() > 0
        )
    elif eligibility_mode == "todos":
        eligible = np.ones(len(df), dtype=bool)
    else:
        raise ValueError(f"Unknown eligibility_mode: {eligibility_mode}")

    return OptimizationProblemData(
        cod_ibge_6=df["cod_ibge_6"].astype(str).to_numpy(),
        nomes=df["nome_municipio"].astype(str).to_numpy(),
        populacao=df["populacao"].to_numpy(dtype=np.int64),
        demand=demand,
        existing_units=df["equipamentos_sus_uso"].to_numpy(dtype=int),
        eligible_mask=eligible,
        dist_km=bundle.dist_km,
        time_min=bundle.time_min,
    )


def compute_as_is_diagnostics(
    bundle: GoldBundle,
    radius_km: float = 60.0,
    metric: Literal["km", "min"] = "km",
) -> dict[str, Any]:
    """Compute deep As-Is diagnostics: coverage, bottlenecks, phantom CNES units, repressed demand & TFD."""
    df = bundle.df_mun.copy()
    meta = bundle.metadata
    val_col = "dist_polo_atual_km" if metric == "km" else "tempo_polo_atual_min"
    df["coberto_atual"] = df[val_col] <= radius_km

    total_pop = float(df["populacao"].sum())
    pop_cov = float(df.loc[df["coberto_atual"], "populacao"].sum())
    pop_desert = total_pop - pop_cov

    avg_geo_km = float((df["populacao"] * df["dist_polo_atual_km"]).sum() / total_pop)
    avg_geo_min = float((df["populacao"] * df["tempo_polo_atual_min"]).sum() / total_pop)

    # Regional breakdown (Região Intermediária IBGE)
    regional = (
        df.groupby("regiao_intermediaria", as_index=False)
        .agg(
            municipios=("cod_ibge_6", "count"),
            populacao=("populacao", "sum"),
            equipamentos_sus=("equipamentos_sus_uso", "sum"),
            polos_ativos=("equipamentos_sus_uso", lambda s: int((s > 0).sum())),
            exames_realizados_12m=("exames_realizados_origem", "sum"),
            pop_coberta=("populacao", lambda s: int(s[df.loc[s.index, "coberto_atual"]].sum())),
            dist_media_polo_km=(
                "dist_polo_atual_km",
                lambda s: float(np.average(s, weights=df.loc[s.index, "populacao"])),
            ),
            tempo_medio_polo_min=(
                "tempo_polo_atual_min",
                lambda s: float(np.average(s, weights=df.loc[s.index, "populacao"])),
            ),
        )
        .sort_values("dist_media_polo_km", ascending=False)
        .reset_index(drop=True)
    )
    regional["equip_por_100k_hab"] = (100_000.0 * regional["equipamentos_sus"] / regional["populacao"]).round(2)
    regional["cobertura_pct"] = (100.0 * regional["pop_coberta"] / regional["populacao"]).round(1)
    regional["exames_por_1000_hab"] = (1000.0 * regional["exames_realizados_12m"] / regional["populacao"]).round(1)

    # Top desert municipalities (uncovered, sorted by population * distance severity)
    deserts = df[~df["coberto_atual"]].copy()
    deserts["indice_criticidade"] = deserts["populacao"] * deserts[val_col]
    top_deserts = (
        deserts.sort_values("indice_criticidade", ascending=False)[
            [
                "cod_ibge_6",
                "nome_municipio",
                "regiao_intermediaria",
                "populacao",
                "polo_atual_nome",
                "dist_polo_atual_km",
                "tempo_polo_atual_min",
                "taxa_exames_1000_hab",
                "elegivel_infra",
            ]
        ]
        .head(30)
        .reset_index(drop=True)
    )

    # Deep Hub Audit: Saturation vs. Phantom / Underutilized CNES equipment
    p50_cap = float(meta.get("empirical_capacity_p50", 2000.0) or 2000.0)
    p75_cap = float(meta.get("empirical_capacity_p75", 4000.0) or 4000.0)
    rec_cap = float(meta.get("recommended_capacity_per_unit", p75_cap) or p75_cap)

    hubs = df[df["equipamentos_sus_uso"] > 0].copy()
    hubs["exames_por_equipamento"] = (hubs["exames_realizados_destino"] / hubs["equipamentos_sus_uso"]).round(0)
    hubs["ocupacao_estimada_pct"] = (100.0 * hubs["exames_por_equipamento"] / max(rec_cap, 1.0)).round(1)
    hubs["pct_externos"] = np.where(
        hubs["exames_realizados_destino"] > 0,
        100.0 * hubs["exames_recebidos_externos"] / hubs["exames_realizados_destino"],
        0.0,
    ).round(1)

    hubs["status_operacional"] = np.select(
        [
            hubs["exames_realizados_destino"] == 0,
            hubs["exames_por_equipamento"] < max(p50_cap * 0.25, 50.0),
            hubs["exames_por_equipamento"] > rec_cap * 1.15,
        ],
        [
            "Sem Produção SIA (Possível Inoperante)",
            "Subutilizado (<25% Mediana)",
            "Saturado (>115% Capacidade)",
        ],
        default="Operação Regular",
    )

    top_hubs = (
        hubs.sort_values("exames_por_equipamento", ascending=False)[
            [
                "cod_ibge_6",
                "nome_municipio",
                "regiao_intermediaria",
                "equipamentos_sus_uso",
                "exames_realizados_destino",
                "exames_por_equipamento",
                "ocupacao_estimada_pct",
                "pct_externos",
                "status_operacional",
            ]
        ]
        .reset_index(drop=True)
    )

    # Repressed Demand Analysis (where realized exams << expected floor 70% of state rate)
    state_rate = float(meta.get("state_rate_per_1000_hab", 0.0) or 0.0)
    df["deficit_exames_reprimidos"] = np.maximum(
        0.0, df["demanda_hibrida"] - df["exames_realizados_origem"]
    ).round(0)
    df["taxa_vs_estado_pct"] = np.where(
        state_rate > 0, 100.0 * df["taxa_exames_1000_hab"].fillna(0.0) / state_rate, 100.0
    ).round(1)

    repressed_df = (
        df[df["deficit_exames_reprimidos"] > 0]
        .sort_values("deficit_exames_reprimidos", ascending=False)[
            [
                "cod_ibge_6",
                "nome_municipio",
                "regiao_intermediaria",
                "populacao",
                "dist_polo_atual_km",
                "polo_atual_nome",
                "exames_realizados_origem",
                "demanda_hibrida",
                "deficit_exames_reprimidos",
                "taxa_exames_1000_hab",
                "taxa_vs_estado_pct",
            ]
        ]
        .reset_index(drop=True)
    )

    # Real SIA Intermunicipal Flows & TFD (Transporte Fora de Domicílio) burden
    inter_all = bundle.df_fluxos[bundle.df_fluxos["fluxo_intermunicipal"]].copy()
    tfd_total_km = float(inter_all["paciente_km_ida_volta"].sum()) if len(inter_all) > 0 else 0.0
    tfd_total_hours = (
        float((2.0 * inter_all["qtd_aprovada"] * inter_all["tempo_min"]).sum() / 60.0)
        if len(inter_all) > 0
        else 0.0
    )
    tfd_total_trips = int(inter_all["qtd_aprovada"].sum()) if len(inter_all) > 0 else 0
    top_inter_flows = (
        inter_all.sort_values("paciente_km_ida_volta", ascending=False)
        .head(50)
        .reset_index(drop=True)
    )

    n_saturated = int((hubs["status_operacional"] == "Saturado (>115% Capacidade)").sum())
    n_phantom = int(
        hubs["status_operacional"].isin(
            ["Sem Produção SIA (Possível Inoperante)", "Subutilizado (<25% Mediana)"]
        ).sum()
    )
    total_repressed_exams = float(df["deficit_exames_reprimidos"].sum())

    # Executive auto-insights tailored to the active equipment
    worst_reg = regional.iloc[0] if len(regional) > 0 else None
    best_reg = regional.iloc[-1] if len(regional) > 0 else None
    insights: list[str] = []
    if worst_reg is not None and best_reg is not None:
        insights.append(
            f"**Desigualdade Regional:** A região **{worst_reg['regiao_intermediaria']}** tem distância média de "
            f"**{worst_reg['dist_media_polo_km']:.1f} km** ({worst_reg['cobertura_pct']:.1f}% coberta), "
            f"enquanto **{best_reg['regiao_intermediaria']}** tem **{best_reg['dist_media_polo_km']:.1f} km** "
            f"({best_reg['cobertura_pct']:.1f}% coberta)."
        )
    insights.append(
        f"**Custo Invisível de TFD:** Pacientes realizaram **{tfd_total_trips:,}** deslocamentos intermunicipais "
        f"no último ano, somando **{tfd_total_km / 1e6:.2f} milhões de km** (ida e volta) e "
        f"**{tfd_total_hours:,.0f} horas** na estrada.".replace(",", ".")
    )
    insights.append(
        f"**Paradoxo da Rede (CNES × SIA):** Dos **{len(hubs)} polos ativos**, **{n_saturated}** operam "
        f"**saturados (>115% da capacidade)** enquanto **{n_phantom}** apresentam produção muito abaixo do esperado "
        f"(subutilizados ou possivelmente inoperantes no CNES). Demanda reprimida estimada: "
        f"**{int(round(total_repressed_exams)):,} exames/ano**.".replace(",", ".")
    )

    summary = {
        "n_municipios": int(len(df)),
        "populacao_total": int(total_pop),
        "equipamentos_sus_uso": int(df["equipamentos_sus_uso"].sum()),
        "equipamentos_sus_exist": int(df["equipamentos_sus_exist"].sum()),
        "n_polos_ativos": int(len(hubs)),
        "n_municipios_deserto": int((~df["coberto_atual"]).sum()),
        "pop_coberta": int(pop_cov),
        "pop_coberta_pct": 100.0 * pop_cov / total_pop,
        "pop_deserto": int(pop_desert),
        "pop_deserto_pct": 100.0 * pop_desert / total_pop,
        "avg_geo_dist_km": avg_geo_km,
        "avg_geo_time_min": avg_geo_min,
        "real_sia_avg_km": float(meta.get("real_sia_avg_km", avg_geo_km)),
        "real_sia_avg_min": float(meta.get("real_sia_avg_min", avg_geo_min)),
        "real_sia_intermunicipal_avg_km": float(meta.get("real_sia_intermunicipal_avg_km", 0.0)),
        "intermunicipal_exams_pct": float(meta.get("intermunicipal_exams_pct", 0.0)),
        "total_realized_exams_12m": int(meta.get("total_realized_exams_12m", 0)),
        "n_polos_saturados": n_saturated,
        "n_polos_subutilizados": n_phantom,
        "total_repressed_exams": int(round(total_repressed_exams)),
        "tfd_total_km_roundtrip": tfd_total_km,
        "tfd_total_hours_roundtrip": tfd_total_hours,
        "tfd_total_trips": tfd_total_trips,
    }

    return {
        "summary": summary,
        "regional_df": regional,
        "top_deserts_df": top_deserts,
        "top_hubs_df": top_hubs,
        "repressed_df": repressed_df,
        "top_inter_flows_df": top_inter_flows,
        "df_mun_enriched": df,
        "executive_insights": insights,
    }
