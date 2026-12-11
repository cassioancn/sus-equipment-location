"""Shared Streamlit state, global sidebar controls, formatting helpers, and cached MILP solvers."""

from __future__ import annotations

import concurrent.futures

import pandas as pd
import streamlit as st

from src.analytics.diagnostics import (
    GoldBundle,
    build_problem_data,
    compute_as_is_diagnostics,
    list_available_equipments,
    load_gold_bundle,
)
from src.config import DEFAULT_EQUIPMENT, DEFAULT_UF, EQUIPMENT_PROFILES
from src.optimization.models import (
    OptimizationConfig,
    compute_comparison_gains,
    solve_location_model,
)

EQUIPMENT_LABELS = {
    "tomografo": "Tomógrafo Computadorizado",
    "ressonancia": "Ressonância Magnética",
    "hemodialise": "Equipamento de Hemodiálise",
}

STRATEGY_LABELS = {
    "hybrid": "Equilibrado (Eficiência + Equidade)",
    "p_median": "Eficiência Logística (p-Mediana)",
    "mclp": "Cobertura Máxima no Raio (MCLP)",
}


def fmt_int(val: float | int) -> str:
    return f"{int(round(float(val or 0))):,}".replace(",", ".")


def fmt_dec(val: float, digits: int = 1) -> str:
    return f"{float(val or 0):,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_brl_compact(val: float) -> str:
    v = float(val or 0.0)
    if abs(v) >= 1_000_000:
        return f"R$ {fmt_dec(v / 1_000_000, 2)} mi"
    if abs(v) >= 1_000:
        return f"R$ {fmt_dec(v / 1_000, 1)} mil"
    return f"R$ {fmt_dec(v, 2)}"


@st.cache_data(show_spinner="Carregando base Gold (IBGE + CNES + SIA + OSRM)...")
def get_bundle(uf: str, equipment_key: str) -> GoldBundle:
    return load_gold_bundle(uf=uf, equipment_key=equipment_key)


@st.cache_data(show_spinner=False)
def get_as_is_diagnostics(uf: str, equipment_key: str, radius_limit: float, metric: str):
    bundle = get_bundle(uf, equipment_key)
    return compute_as_is_diagnostics(bundle, radius_km=radius_limit, metric=metric)  # type: ignore[arg-type]


@st.cache_data(show_spinner="Resolvendo modelo MILP (HiGHS)...")
def run_cached_optimization(
    uf: str,
    equipment_key: str,
    model_type: str,
    p_new: int,
    metric: str,
    radius_limit: float,
    demand_mode: str,
    eligibility_mode: str,
    min_population: int,
    capacitated: bool,
    capacity_per_unit: float,
    allow_expansion_at_existing: bool,
    max_new_per_municipality: int,
    hybrid_equity_weight: float,
):
    bundle = get_bundle(uf, equipment_key)
    problem = build_problem_data(
        bundle,
        demand_mode=demand_mode,  # type: ignore[arg-type]
        eligibility_mode=eligibility_mode,  # type: ignore[arg-type]
        min_population=min_population,
    )
    nearest_k = 20 if capacitated else None
    cfg_base = OptimizationConfig(
        model_type=model_type,  # type: ignore[arg-type]
        p_new=0,
        metric=metric,  # type: ignore[arg-type]
        radius_limit=radius_limit,
        capacitated=capacitated,
        capacity_per_unit=capacity_per_unit,
        allow_expansion_at_existing=allow_expansion_at_existing,
        max_new_per_municipality=max_new_per_municipality,
        hybrid_equity_weight=hybrid_equity_weight,
        nearest_k_candidates=nearest_k,
    )
    cfg_opt = OptimizationConfig(
        model_type=model_type,  # type: ignore[arg-type]
        p_new=p_new,
        metric=metric,  # type: ignore[arg-type]
        radius_limit=radius_limit,
        capacitated=capacitated,
        capacity_per_unit=capacity_per_unit,
        allow_expansion_at_existing=allow_expansion_at_existing,
        max_new_per_municipality=max_new_per_municipality,
        hybrid_equity_weight=hybrid_equity_weight,
        nearest_k_candidates=nearest_k,
    )
    res_base = solve_location_model(problem, cfg_base)
    res_opt = solve_location_model(problem, cfg_opt)
    gains = compute_comparison_gains(res_base, res_opt)
    return res_base, res_opt, gains


@st.cache_data(show_spinner="Comparando estratégias (Equilibrado × p-Mediana × MCLP)...")
def run_cached_strategy_comparison(
    uf: str,
    equipment_key: str,
    p_new: int,
    metric: str,
    radius_limit: float,
    demand_mode: str,
    eligibility_mode: str,
    min_population: int,
    capacitated: bool,
    capacity_per_unit: float,
    allow_expansion_at_existing: bool,
    max_new_per_municipality: int,
    hybrid_equity_weight: float,
) -> pd.DataFrame:
    rows = []
    for mtype in ("hybrid", "p_median", "mclp"):
        _, res_o, gains = run_cached_optimization(
            uf=uf,
            equipment_key=equipment_key,
            model_type=mtype,
            p_new=p_new,
            metric=metric,
            radius_limit=radius_limit,
            demand_mode=demand_mode,
            eligibility_mode=eligibility_mode,
            min_population=min_population,
            capacitated=capacitated,
            capacity_per_unit=capacity_per_unit,
            allow_expansion_at_existing=allow_expansion_at_existing,
            max_new_per_municipality=max_new_per_municipality,
            hybrid_equity_weight=hybrid_equity_weight,
        )
        cov_key = "pop_covered_assigned_pct" if capacitated else "pop_covered_geo_pct"
        cov_gain_key = "pop_coverage_gain_assigned_pp" if capacitated else "pop_coverage_gain_geo_pp"
        n_new_polos = int((res_o.selected_hubs_df["equipamentos_existentes"] == 0).sum()) if len(res_o.selected_hubs_df) else 0
        n_reforcos = int((res_o.selected_hubs_df["equipamentos_existentes"] > 0).sum()) if len(res_o.selected_hubs_df) else 0
        top_cities = ", ".join(res_o.selected_hubs_df["nome_municipio"].head(4).tolist())
        rows.append(
            {
                "Estratégia": STRATEGY_LABELS[mtype],
                "model_type": mtype,
                "Dist. Média (km)": round(res_o.kpis["avg_dist_km_demand"], 1),
                "Redução Dist. (km)": round(gains["km_saved_per_patient"], 1),
                "Tempo Médio (min)": round(res_o.kpis["avg_time_min_demand"], 1),
                "Cobertura no Raio (%)": round(res_o.kpis[cov_key], 1),
                "Ganho Cobertura (p.p.)": round(gains[cov_gain_key], 2),
                "Km Evitados/Ano (M)": round(gains["annual_km_saved_roundtrip"] / 1e6, 2),
                "Novos / Reforços": f"{n_new_polos} novos · {n_reforcos} reforços",
                "Principais Cidades": top_cities,
            }
        )
    return pd.DataFrame(rows)


@st.cache_data(show_spinner="Calculando curva de retorno marginal (P = 0 até P_max)...")
def run_cached_sensitivity(
    uf: str,
    equipment_key: str,
    p_max: int,
    metric: str,
    radius_limit: float,
    demand_mode: str,
    eligibility_mode: str,
    min_population: int,
    capacitated: bool,
    capacity_per_unit: float,
    allow_expansion_at_existing: bool,
) -> pd.DataFrame:
    bundle = get_bundle(uf, equipment_key)
    problem = build_problem_data(
        bundle,
        demand_mode=demand_mode,  # type: ignore[arg-type]
        eligibility_mode=eligibility_mode,  # type: ignore[arg-type]
        min_population=min_population,
    )
    p_vals = list(range(0, p_max + 1))

    def _solve_one(task: tuple[str, int]) -> dict:
        mtype, p = task
        cfg = OptimizationConfig(
            model_type=mtype,  # type: ignore[arg-type]
            p_new=p,
            metric=metric,  # type: ignore[arg-type]
            radius_limit=radius_limit,
            capacitated=capacitated,
            capacity_per_unit=capacity_per_unit,
            allow_expansion_at_existing=allow_expansion_at_existing,
            hybrid_equity_weight=0.5,
            nearest_k_candidates=20 if capacitated else None,
            mip_rel_gap=2e-2,
            time_limit_sec=12.0,
        )
        res = solve_location_model(problem, cfg)
        return {
            "p_new": p,
            "model_type": mtype,
            "avg_dist_km_demand": res.kpis["avg_dist_km_demand"],
            "avg_time_min_demand": res.kpis["avg_time_min_demand"],
            "pop_covered_geo_pct": res.kpis["pop_covered_geo_pct"],
            "pop_covered_assigned_pct": res.kpis["pop_covered_assigned_pct"],
            "unmet_demand_pct": res.kpis["unmet_demand_pct"],
            "annual_patient_km_roundtrip": res.kpis["annual_patient_km_roundtrip"],
            "solve_time_sec": res.solve_time_sec,
        }

    tasks = [(m, p) for m in ("hybrid", "p_median", "mclp") for p in p_vals]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        rows = list(ex.map(_solve_one, tasks))
    return pd.DataFrame(rows)


def render_sidebar_controls() -> dict:
    """Render minimal, cohesive global filters inside the sidebar (below st.navigation)."""
    avail_eqs = list_available_equipments(DEFAULT_UF)

    if "sus_eq_key" not in st.session_state or st.session_state["sus_eq_key"] not in avail_eqs:
        st.session_state["sus_eq_key"] = DEFAULT_EQUIPMENT if DEFAULT_EQUIPMENT in avail_eqs else avail_eqs[0]
    if "sus_metric" not in st.session_state:
        st.session_state["sus_metric"] = "km"

    with st.sidebar:
        st.markdown('<div class="sb-section-label">Recorte Analítico</div>', unsafe_allow_html=True)

        eq_key = st.selectbox(
            "Equipamento SUS",
            options=avail_eqs,
            index=avail_eqs.index(st.session_state["sus_eq_key"]),
            format_func=lambda k: EQUIPMENT_LABELS.get(k, EQUIPMENT_PROFILES[k].display_name),
            key="sidebar_eq_select",
        )
        eq_changed = eq_key != st.session_state["sus_eq_key"]
        st.session_state["sus_eq_key"] = eq_key

        bundle = get_bundle(DEFAULT_UF, eq_key)
        meta = bundle.metadata

        metric_choice = st.segmented_control(
            "Métrica de deslocamento",
            options=["km", "min"],
            default=st.session_state["sus_metric"],
            format_func=lambda m: "Distância (km)" if m == "km" else "Tempo (min)",
            key="sidebar_metric_seg",
            width="stretch",
        )
        if not metric_choice:
            metric_choice = st.session_state["sus_metric"]
        metric_changed = metric_choice != st.session_state["sus_metric"]
        st.session_state["sus_metric"] = metric_choice
        unit_lbl = "km" if metric_choice == "km" else "min"

        default_rad = int(meta["default_radius_km"] if metric_choice == "km" else meta["default_radius_min"])
        if "sus_radius" not in st.session_state or eq_changed or metric_changed:
            st.session_state["sus_radius"] = default_rad

        radius_limit = float(
            st.slider(
                f"Raio alvo ({unit_lbl})",
                min_value=20,
                max_value=150,
                value=int(st.session_state["sus_radius"]),
                step=5,
                help="Distância ou tempo máximo desejável até um polo SUS ativo.",
            )
        )
        st.session_state["sus_radius"] = int(radius_limit)

        st.markdown(
            f'<div class="sb-meta-card">'
            f'<div><b>UF:</b> Rio Grande do Sul ({meta["uf"]}) · 497 mun.</div>'
            f'<div><b>CNES:</b> {meta["cnes_competence"]} · {fmt_int(meta["total_existing_sus_units"])} unid. ({meta["n_hubs_with_sus_units"]} polos)</div>'
            f'<div><b>SIA-SUS 12m:</b> {fmt_int(meta["total_realized_exams_12m"])} exames</div>'
            f'<div><b>Malha OSRM:</b> {fmt_int(meta["osrm_total_pairs"])} rotas reais</div>'
            f'</div>',
            unsafe_allow_html=True,
        )

    ctx = {
        "uf": DEFAULT_UF,
        "equipment_key": eq_key,
        "equipment_label": EQUIPMENT_LABELS.get(eq_key, meta["equipment_display_name"]),
        "metric": metric_choice,
        "unit_lbl": unit_lbl,
        "radius_limit": radius_limit,
        "bundle": bundle,
    }
    st.session_state["sus_ctx"] = ctx
    return ctx


def get_active_context() -> dict:
    """Retrieve context built by app/main.py, or initialize it when a view is run standalone in tests."""
    if "sus_ctx" in st.session_state:
        return st.session_state["sus_ctx"]
    return render_sidebar_controls()
