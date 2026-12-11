"""Operations Research (MILP) optimization engine for SUS high-complexity equipment location.

Implements three Brownfield (expansion from existing network) MILP formulations using
vectorized sparse matrices and the HiGHS C++ MILP solver (`scipy.optimize.milp`):
  1. `p_median`: Capacitated or Uncapacitated Brownfield p-Median (Efficiency focus)
  2. `mclp`: Capacitated or Uncapacitated Brownfield Maximal Covering Location Problem (Equity focus)
  3. `hybrid`: Weighted Efficiency + Excess-Radius Penalty (Equity-Efficiency trade-off)
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import Bounds, LinearConstraint, milp

ModelType = Literal["p_median", "mclp", "hybrid"]
CostMetric = Literal["km", "min"]


@dataclass
class OptimizationConfig:
    model_type: ModelType = "p_median"
    p_new: int = 5
    metric: CostMetric = "km"
    radius_limit: float = 60.0
    capacitated: bool = True
    capacity_per_unit: float = 6000.0
    max_new_per_municipality: int = 2
    allow_expansion_at_existing: bool = True
    hybrid_equity_weight: float = 0.5
    hybrid_excess_penalty: float = 3.0
    time_limit_sec: float = 20.0
    mip_rel_gap: float = 2e-3
    # Optional speed knob for very large capacitated instances (None = exact full matrix)
    nearest_k_candidates: int | None = None


@dataclass
class OptimizationProblemData:
    cod_ibge_6: np.ndarray
    nomes: np.ndarray
    populacao: np.ndarray
    demand: np.ndarray
    existing_units: np.ndarray
    eligible_mask: np.ndarray
    dist_km: np.ndarray
    time_min: np.ndarray

    def __post_init__(self) -> None:
        n = len(self.cod_ibge_6)
        assert self.dist_km.shape == (n, n), "dist_km must be (n, n)"
        assert self.time_min.shape == (n, n), "time_min must be (n, n)"
        assert len(self.demand) == n
        assert len(self.existing_units) == n
        assert len(self.eligible_mask) == n


@dataclass
class OptimizationResult:
    config: OptimizationConfig
    status: str
    solve_time_sec: float
    mip_gap: float
    new_units: np.ndarray
    total_units: np.ndarray
    assigned_dest_idx: np.ndarray
    assigned_dist_km: np.ndarray
    assigned_time_min: np.ndarray
    hub_load: np.ndarray
    unmet_demand: np.ndarray
    kpis: dict[str, float] = field(default_factory=dict)
    selected_hubs_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    allocations_df: pd.DataFrame = field(default_factory=pd.DataFrame)


def _get_cost_matrix(data: OptimizationProblemData, metric: CostMetric) -> np.ndarray:
    return data.dist_km if metric == "km" else data.time_min


def _effective_cost_matrix(data: OptimizationProblemData, cfg: OptimizationConfig) -> np.ndarray:
    base = _get_cost_matrix(data, cfg.metric).astype(np.float64)
    if cfg.model_type == "hybrid":
        excess = np.maximum(0.0, base - cfg.radius_limit)
        lam = float(np.clip(cfg.hybrid_equity_weight, 0.0, 1.0))
        return base + lam * cfg.hybrid_excess_penalty * excess
    return base


def _compute_kpis(
    data: OptimizationProblemData,
    cfg: OptimizationConfig,
    new_units: np.ndarray,
    assigned_dist_km: np.ndarray,
    assigned_time_min: np.ndarray,
    hub_load: np.ndarray,
    unmet_demand: np.ndarray,
) -> dict[str, float]:
    pop = data.populacao.astype(np.float64)
    w = data.demand.astype(np.float64)
    total_pop = float(pop.sum())
    total_w = float(w.sum())
    served_w = np.maximum(0.0, w - unmet_demand)
    total_served_w = float(served_w.sum())

    total_units = data.existing_units + new_units
    open_idx = np.where(total_units > 0)[0]

    # Distance to nearest open facility (geographic accessibility)
    if len(open_idx) > 0:
        nearest_km = data.dist_km[:, open_idx].min(axis=1)
        nearest_min = data.time_min[:, open_idx].min(axis=1)
    else:
        nearest_km = np.full(len(pop), np.nan)
        nearest_min = np.full(len(pop), np.nan)

    metric_assigned = assigned_dist_km if cfg.metric == "km" else assigned_time_min
    metric_nearest = nearest_km if cfg.metric == "km" else nearest_min

    # Covered within radius_limit (for capacitated models, count fraction of served demand within radius)
    served_frac = np.where(w > 0, served_w / np.where(w > 0, w, 1.0), 1.0)
    covered_assigned_mask = (metric_assigned <= cfg.radius_limit + 1e-6) & (served_frac > 0.5)
    covered_geo_mask = metric_nearest <= cfg.radius_limit + 1e-6

    # Use total demand weights w for travel metrics so MCLP and p-Median are comparable on the same population base
    # (for uncovered MCLP nodes, assigned_dist_km already reflects the nearest open hub distance).
    avg_km_demand = (
        float(np.sum(w * assigned_dist_km) / total_w) if total_w > 0 else 0.0
    )
    avg_min_demand = (
        float(np.sum(w * assigned_time_min) / total_w) if total_w > 0 else 0.0
    )
    avg_km_pop = float(np.sum(pop * assigned_dist_km) / total_pop) if total_pop > 0 else 0.0
    avg_min_pop = float(np.sum(pop * assigned_time_min) / total_pop) if total_pop > 0 else 0.0

    # Round-trip annual patient-km and patient-hours (2x one-way * annual exams)
    annual_patient_km = float(2.0 * np.sum(w * assigned_dist_km))
    annual_patient_hours = float(2.0 * np.sum(w * assigned_time_min) / 60.0)

    pop_covered_geo = float(pop[covered_geo_mask].sum())
    pop_covered_assigned = float(pop[covered_assigned_mask].sum())
    demand_covered_assigned = float(served_w[covered_assigned_mask].sum())

    total_cap = float(np.sum(total_units) * cfg.capacity_per_unit) if cfg.capacitated else np.inf
    util_pct = (100.0 * total_served_w / total_cap) if (cfg.capacitated and total_cap > 0) else 0.0

    return {
        "n_existing_units": float(data.existing_units.sum()),
        "n_new_units": float(new_units.sum()),
        "n_total_units": float(total_units.sum()),
        "n_hubs_with_equipment": float(len(open_idx)),
        "avg_dist_km_demand": avg_km_demand,
        "avg_time_min_demand": avg_min_demand,
        "avg_dist_km_pop": avg_km_pop,
        "avg_time_min_pop": avg_min_pop,
        "p90_dist_km_pop": float(np.percentile(assigned_dist_km, 90)),
        "p90_time_min_pop": float(np.percentile(assigned_time_min, 90)),
        "max_dist_km": float(np.max(assigned_dist_km)),
        "annual_patient_km_roundtrip": annual_patient_km,
        "annual_patient_hours_roundtrip": annual_patient_hours,
        "pop_covered_geo": pop_covered_geo,
        "pop_covered_geo_pct": 100.0 * pop_covered_geo / total_pop if total_pop > 0 else 0.0,
        "pop_covered_assigned": pop_covered_assigned,
        "pop_covered_assigned_pct": 100.0 * pop_covered_assigned / total_pop if total_pop > 0 else 0.0,
        "demand_covered_pct": 100.0 * demand_covered_assigned / total_w if total_w > 0 else 0.0,
        "unmet_demand": float(unmet_demand.sum()),
        "unmet_demand_pct": 100.0 * float(unmet_demand.sum()) / total_w if total_w > 0 else 0.0,
        "avg_capacity_util_pct": util_pct,
    }


def _build_outputs(
    data: OptimizationProblemData,
    cfg: OptimizationConfig,
    status: str,
    solve_time: float,
    mip_gap: float,
    new_units: np.ndarray,
    assigned_dest_idx: np.ndarray,
    assigned_dist_km: np.ndarray,
    assigned_time_min: np.ndarray,
    hub_load: np.ndarray,
    unmet_demand: np.ndarray,
) -> OptimizationResult:
    total_units = data.existing_units + new_units
    kpis = _compute_kpis(
        data, cfg, new_units, assigned_dist_km, assigned_time_min, hub_load, unmet_demand
    )

    # Selected hubs DataFrame
    sel_idx = np.where(new_units > 0)[0]
    hub_rows = []
    for j in sel_idx:
        served_muns = np.where(assigned_dest_idx == j)[0]
        cap_j = total_units[j] * cfg.capacity_per_unit if cfg.capacitated else np.nan
        util_j = (100.0 * hub_load[j] / cap_j) if (cfg.capacitated and cap_j > 0) else np.nan
        exist_j = int(data.existing_units[j])
        new_j = int(new_units[j])
        n_served = int(len(served_muns))
        pop_served = int(data.populacao[served_muns].sum())
        if exist_j == 0:
            tipo_int = "Novo Polo Regional"
            justif = (
                f"Abre polo inédito atendendo {n_served} município(s) "
                f"({pop_served:,} hab.)".replace(",", ".")
            )
        else:
            tipo_int = "Reforço de Capacidade"
            justif = (
                f"Expande polo existente ({exist_j}→{exist_j + new_j} unid.) "
                f"para absorver {int(round(hub_load[j])):,} exames/ano".replace(",", ".")
            )
        hub_rows.append(
            {
                "cod_ibge_6": str(data.cod_ibge_6[j]),
                "nome_municipio": str(data.nomes[j]),
                "tipo_intervencao": tipo_int,
                "equipamentos_existentes": exist_j,
                "novos_equipamentos": new_j,
                "total_equipamentos": int(total_units[j]),
                "populacao_municipio": int(data.populacao[j]),
                "municipios_atendidos": n_served,
                "populacao_atendida": pop_served,
                "demanda_alocada": float(hub_load[j]),
                "capacidade_total": float(cap_j) if cfg.capacitated else np.nan,
                "ocupacao_pct": float(util_j) if cfg.capacitated else np.nan,
                "justificativa": justif,
            }
        )
    selected_hubs_df = (
        pd.DataFrame(hub_rows).sort_values(
            ["novos_equipamentos", "demanda_alocada"], ascending=[False, False]
        ).reset_index(drop=True)
        if hub_rows
        else pd.DataFrame(
            columns=[
                "cod_ibge_6", "nome_municipio", "tipo_intervencao", "equipamentos_existentes",
                "novos_equipamentos", "total_equipamentos", "populacao_municipio",
                "municipios_atendidos", "populacao_atendida", "demanda_alocada",
                "capacidade_total", "ocupacao_pct", "justificativa",
            ]
        )
    )

    allocations_df = pd.DataFrame(
        {
            "cod_ibge_6": data.cod_ibge_6,
            "nome_municipio": data.nomes,
            "populacao": data.populacao,
            "demanda": data.demand,
            "equipamentos_existentes": data.existing_units,
            "novos_equipamentos": new_units,
            "total_equipamentos": total_units,
            "polo_destino_ibge_6": data.cod_ibge_6[assigned_dest_idx],
            "polo_destino_nome": data.nomes[assigned_dest_idx],
            "distancia_km": assigned_dist_km,
            "tempo_min": assigned_time_min,
            "demanda_nao_atendida": unmet_demand,
            "coberto_no_raio": (
                (assigned_dist_km if cfg.metric == "km" else assigned_time_min)
                <= cfg.radius_limit + 1e-6
            ),
        }
    )

    return OptimizationResult(
        config=cfg,
        status=status,
        solve_time_sec=solve_time,
        mip_gap=mip_gap,
        new_units=new_units,
        total_units=total_units,
        assigned_dest_idx=assigned_dest_idx,
        assigned_dist_km=assigned_dist_km,
        assigned_time_min=assigned_time_min,
        hub_load=hub_load,
        unmet_demand=unmet_demand,
        kpis=kpis,
        selected_hubs_df=selected_hubs_df,
        allocations_df=allocations_df,
    )


def _solve_uncapacitated_p_median(
    data: OptimizationProblemData, cfg: OptimizationConfig
) -> OptimizationResult:
    """Exact Uncapacitated Brownfield p-Median (or Hybrid) using dominance pruning.

    Any demand node i will never use a newly opened candidate j if cost[i, j] >= current_best[i].
    """
    t0 = time.perf_counter()
    n = len(data.cod_ibge_6)
    cost = _effective_cost_matrix(data, cfg)
    w = data.demand.astype(np.float64)
    existing = data.existing_units.astype(int)

    existing_idx = np.where(existing > 0)[0]
    elig_mask = data.eligible_mask.copy()
    if not cfg.allow_expansion_at_existing:
        elig_mask = elig_mask & (existing == 0)
    # In uncapacitated mode, opening a 2nd unit at an already-open site yields zero travel gain
    elig_new_idx = np.where(elig_mask & (existing == 0))[0]

    # Current nearest existing hub for each demand node
    if len(existing_idx) > 0:
        cur_sub = cost[:, existing_idx]
        cur_best_pos = np.argmin(cur_sub, axis=1)
        cur_best_hub = existing_idx[cur_best_pos]
        cur_best_cost = cur_sub[np.arange(n), cur_best_pos]
    else:
        cur_best_hub = np.full(n, -1, dtype=int)
        cur_best_cost = np.full(n, np.inf, dtype=np.float64)

    if cfg.p_new <= 0 or len(elig_new_idx) == 0:
        if len(existing_idx) == 0:
            raise ValueError("Cannot solve with p_new=0 and no existing equipment.")
        new_units = np.zeros(n, dtype=int)
        assigned_km = data.dist_km[np.arange(n), cur_best_hub]
        assigned_min = data.time_min[np.arange(n), cur_best_hub]
        hub_load = np.bincount(cur_best_hub, weights=w, minlength=n)
        return _build_outputs(
            data, cfg, "optimal", time.perf_counter() - t0, 0.0,
            new_units, cur_best_hub, assigned_km, assigned_min, hub_load, np.zeros(n),
        )

    # Build sparse active pairs (i, k_cand) where candidate j = elig_new_idx[k_cand] improves on cur_best_cost[i]
    m_cand = len(elig_new_idx)
    cand_costs = cost[:, elig_new_idx]  # (n, m_cand)
    improving_mask = cand_costs < (cur_best_cost[:, None] - 1e-9)
    pair_i, pair_k = np.where(improving_mask)
    n_pairs = len(pair_i)

    # Variables:
    #   [0 .. m_cand - 1]               : y_k in {0, 1}
    #   [m_cand .. m_cand + n_pairs - 1]: x_p in [0, 1] (assigning i to new candidate k)
    #   If existing_idx is non-empty, residual (1 - sum_k x_{ik}) automatically stays at cur_best_hub[i]
    #   with objective savings = w[i] * (cand_costs[i, k] - cur_best_cost[i]) < 0!
    has_existing = len(existing_idx) > 0
    if has_existing:
        n_vars = m_cand + n_pairs
        c = np.zeros(n_vars, dtype=np.float64)
        # Minimize negative savings = maximize savings
        c[m_cand:] = w[pair_i] * (cand_costs[pair_i, pair_k] - cur_best_cost[pair_i])
        integrality = np.zeros(n_vars, dtype=int)
        integrality[:m_cand] = 1
        lb = np.zeros(n_vars, dtype=np.float64)
        ub = np.ones(n_vars, dtype=np.float64)

        # Constraints:
        # 1) sum_k y_k <= P                                (1 row)
        # 2) sum_{p: i(p)=i} x_p <= 1  for each i in 0..n-1 (n rows)
        # 3) x_p - y_{k(p)} <= 0       for each p           (n_pairs rows)
        n_rows = 1 + n + n_pairs
        rows_idx = np.concatenate([
            np.zeros(m_cand, dtype=int),
            1 + pair_i,
            1 + n + np.arange(n_pairs, dtype=int),
            1 + n + np.arange(n_pairs, dtype=int),
        ])
        cols_idx = np.concatenate([
            np.arange(m_cand, dtype=int),
            m_cand + np.arange(n_pairs, dtype=int),
            m_cand + np.arange(n_pairs, dtype=int),
            pair_k,
        ])
        vals = np.concatenate([
            np.ones(m_cand, dtype=np.float64),
            np.ones(n_pairs, dtype=np.float64),
            np.ones(n_pairs, dtype=np.float64),
            -np.ones(n_pairs, dtype=np.float64),
        ])
        A = sparse.csc_matrix((vals, (rows_idx, cols_idx)), shape=(n_rows, n_vars))
        c_lb = np.full(n_rows, -np.inf, dtype=np.float64)
        c_ub = np.concatenate([
            np.array([float(cfg.p_new)]),
            np.ones(n, dtype=np.float64),
            np.zeros(n_pairs, dtype=np.float64),
        ])
    else:
        # Greenfield (no existing equipment): sum_k x_{ik} == 1 for all i
        n_vars = m_cand + n_pairs
        c = np.zeros(n_vars, dtype=np.float64)
        c[m_cand:] = w[pair_i] * cand_costs[pair_i, pair_k]
        integrality = np.zeros(n_vars, dtype=int)
        integrality[:m_cand] = 1
        lb = np.zeros(n_vars, dtype=np.float64)
        ub = np.ones(n_vars, dtype=np.float64)

        n_rows = 1 + n + n_pairs
        rows_idx = np.concatenate([
            np.zeros(m_cand, dtype=int),
            1 + pair_i,
            1 + n + np.arange(n_pairs, dtype=int),
            1 + n + np.arange(n_pairs, dtype=int),
        ])
        cols_idx = np.concatenate([
            np.arange(m_cand, dtype=int),
            m_cand + np.arange(n_pairs, dtype=int),
            m_cand + np.arange(n_pairs, dtype=int),
            pair_k,
        ])
        vals = np.concatenate([
            np.ones(m_cand, dtype=np.float64),
            np.ones(n_pairs, dtype=np.float64),
            np.ones(n_pairs, dtype=np.float64),
            -np.ones(n_pairs, dtype=np.float64),
        ])
        A = sparse.csc_matrix((vals, (rows_idx, cols_idx)), shape=(n_rows, n_vars))
        c_lb = np.concatenate([
            np.array([-np.inf]),
            np.ones(n, dtype=np.float64),
            np.full(n_pairs, -np.inf),
        ])
        c_ub = np.concatenate([
            np.array([float(cfg.p_new)]),
            np.ones(n, dtype=np.float64),
            np.zeros(n_pairs, dtype=np.float64),
        ])

    res = milp(
        c=c,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(A, c_lb, c_ub),
        options={"time_limit": cfg.time_limit_sec, "mip_rel_gap": cfg.mip_rel_gap},
    )
    solve_time = time.perf_counter() - t0
    if not res.success:
        raise RuntimeError(f"MILP failed (status={res.status}): {res.message}")

    y_sol = np.rint(res.x[:m_cand]).astype(int)
    new_units = np.zeros(n, dtype=int)
    new_units[elig_new_idx] = y_sol

    total_units = existing + new_units
    open_idx = np.where(total_units > 0)[0]
    sub_cost = cost[:, open_idx]
    best_pos = np.argmin(sub_cost, axis=1)
    assigned_dest = open_idx[best_pos]
    assigned_km = data.dist_km[np.arange(n), assigned_dest]
    assigned_min = data.time_min[np.arange(n), assigned_dest]
    hub_load = np.bincount(assigned_dest, weights=w, minlength=n)
    gap = float(getattr(res, "mip_gap", 0.0) or 0.0)
    status = "optimal" if res.status == 0 else "feasible"

    return _build_outputs(
        data, cfg, status, solve_time, gap,
        new_units, assigned_dest, assigned_km, assigned_min, hub_load, np.zeros(n),
    )


def _solve_capacitated_p_median(
    data: OptimizationProblemData, cfg: OptimizationConfig
) -> OptimizationResult:
    """Capacitated Brownfield p-Median (or Hybrid) with unmet-demand safeguard."""
    t0 = time.perf_counter()
    n = len(data.cod_ibge_6)
    cost = _effective_cost_matrix(data, cfg)
    w = data.demand.astype(np.float64)
    existing = data.existing_units.astype(int)
    cap = float(cfg.capacity_per_unit)

    elig_mask = data.eligible_mask.copy()
    if not cfg.allow_expansion_at_existing:
        elig_mask = elig_mask & (existing == 0)

    # Supply sites = existing poles U eligible candidates
    supply_mask = (existing > 0) | (elig_mask & (cfg.p_new > 0))
    supply_idx = np.where(supply_mask)[0]
    m_sup = len(supply_idx)
    if m_sup == 0:
        raise ValueError("No supply sites available (no existing units and no eligible candidates).")

    can_add_mask = elig_mask[supply_idx] & (cfg.p_new > 0)
    cand_local_idx = np.where(can_add_mask)[0]
    m_cand = len(cand_local_idx)

    # Build active (i, s) flow pairs
    sub_cost = cost[:, supply_idx]  # (n, m_sup)
    if cfg.nearest_k_candidates is not None and cfg.nearest_k_candidates < m_sup:
        # Keep nearest existing hubs (up to 60 — enough to absorb metro overflow with 0 unmet demand)
        # + nearest K new-only candidates per demand node (keeps linking cuts compact & fast)
        keep_mask = np.zeros((n, m_sup), dtype=bool)
        existing_local = np.where(existing[supply_idx] > 0)[0]
        if len(existing_local) > 0:
            k_ex = min(60, len(existing_local))
            if k_ex < len(existing_local):
                ex_costs = sub_cost[:, existing_local]
                near_ex = np.argpartition(ex_costs, k_ex - 1, axis=1)[:, :k_ex]
                keep_mask[np.arange(n)[:, None], existing_local[near_ex]] = True
            else:
                keep_mask[:, existing_local] = True

        new_local = np.where((existing[supply_idx] == 0) & can_add_mask)[0]
        if len(new_local) > 0:
            k_new = min(cfg.nearest_k_candidates, len(new_local))
            new_costs = sub_cost[:, new_local]
            if k_new < len(new_local):
                near_new = np.argpartition(new_costs, k_new - 1, axis=1)[:, :k_new]
                keep_mask[np.arange(n)[:, None], new_local[near_new]] = True
            else:
                keep_mask[:, new_local] = True

        pair_i, pair_s = np.where(keep_mask)
    else:
        pair_i = np.repeat(np.arange(n, dtype=int), m_sup)
        pair_s = np.tile(np.arange(m_sup, dtype=int), n)
    n_pairs = len(pair_i)

    # Variables:
    #   [0 .. m_cand - 1]                         : y_k in {0, ..., U} (new units at cand_local_idx[k])
    #   [m_cand .. m_cand + n_pairs - 1]          : x_p in [0, 1] (fraction of demand i served by supply s)
    #   [m_cand + n_pairs .. m_cand + n_pairs+n-1]: u_i in [0, 1] (unmet demand fraction safeguard)
    n_vars = m_cand + n_pairs + n
    penalty_unmet = max(float(np.max(sub_cost)) * 50.0, 10000.0)

    c = np.zeros(n_vars, dtype=np.float64)
    c[m_cand : m_cand + n_pairs] = w[pair_i] * sub_cost[pair_i, pair_s]
    c[m_cand + n_pairs :] = w * penalty_unmet

    integrality = np.zeros(n_vars, dtype=int)
    integrality[:m_cand] = 1

    lb = np.zeros(n_vars, dtype=np.float64)
    ub = np.ones(n_vars, dtype=np.float64)
    if m_cand > 0:
        ub[:m_cand] = float(min(cfg.max_new_per_municipality, max(cfg.p_new, 0)))

    # Constraints:
    # 1) sum_k y_k <= P                                              (1 row)
    # 2) sum_{s} x_{is} + u_i == 1                   for i = 0..n-1  (n rows)
    # 3) sum_{i} w_i x_{is} - C * y_{k(s)} <= C*E_s  for s = 0..m-1  (m_sup rows)
    # 4) STRONG LINKING CUTS (tightens LP relaxation by >100x!):
    #    x_{is} - y_{k(s)} <= 0   for every pair (i, s) where E_s == 0
    #    (Valid for integer y >= 0: if y=0 -> x=0; if y>=1 -> redundant with x<=1.)
    sup_to_cand = np.full(m_sup, -1, dtype=int)
    if m_cand > 0:
        sup_to_cand[cand_local_idx] = np.arange(m_cand, dtype=int)

    new_only_sup = (existing[supply_idx] == 0) & (sup_to_cand >= 0)
    link_pair_mask = new_only_sup[pair_s]
    link_pair_idx = np.where(link_pair_mask)[0]
    n_links = len(link_pair_idx)

    n_rows = 1 + n + m_sup + n_links

    row_parts = []
    col_parts = []
    val_parts = []

    # Row 0: budget
    if m_cand > 0:
        row_parts.append(np.zeros(m_cand, dtype=int))
        col_parts.append(np.arange(m_cand, dtype=int))
        val_parts.append(np.ones(m_cand, dtype=np.float64))

    # Rows 1..n: demand satisfaction
    row_parts.append(1 + pair_i)
    col_parts.append(m_cand + np.arange(n_pairs, dtype=int))
    val_parts.append(np.ones(n_pairs, dtype=np.float64))

    row_parts.append(1 + np.arange(n, dtype=int))
    col_parts.append(m_cand + n_pairs + np.arange(n, dtype=int))
    val_parts.append(np.ones(n, dtype=np.float64))

    # Rows 1+n..1+n+m_sup-1: capacity at each supply site
    row_parts.append(1 + n + pair_s)
    col_parts.append(m_cand + np.arange(n_pairs, dtype=int))
    val_parts.append(w[pair_i])

    if m_cand > 0:
        row_parts.append(1 + n + cand_local_idx)
        col_parts.append(np.arange(m_cand, dtype=int))
        val_parts.append(np.full(m_cand, -cap, dtype=np.float64))

    # Strong linking cuts: x_p - y_{k(s(p))} <= 0
    if n_links > 0:
        link_rows = 1 + n + m_sup + np.arange(n_links, dtype=int)
        row_parts.append(link_rows)
        col_parts.append(m_cand + link_pair_idx)
        val_parts.append(np.ones(n_links, dtype=np.float64))

        row_parts.append(link_rows)
        col_parts.append(sup_to_cand[pair_s[link_pair_idx]])
        val_parts.append(-np.ones(n_links, dtype=np.float64))

    A = sparse.csc_matrix(
        (np.concatenate(val_parts), (np.concatenate(row_parts), np.concatenate(col_parts))),
        shape=(n_rows, n_vars),
    )

    c_lb = np.concatenate([
        np.array([-np.inf]),
        np.ones(n, dtype=np.float64),
        np.full(m_sup + n_links, -np.inf),
    ])
    c_ub = np.concatenate([
        np.array([float(cfg.p_new)]),
        np.ones(n, dtype=np.float64),
        cap * existing[supply_idx].astype(np.float64),
        np.zeros(n_links, dtype=np.float64),
    ])

    res = milp(
        c=c,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(A, c_lb, c_ub),
        options={"time_limit": cfg.time_limit_sec, "mip_rel_gap": cfg.mip_rel_gap},
    )
    solve_time = time.perf_counter() - t0
    if res.x is None:
        raise RuntimeError(f"Capacitated p-Median MILP failed (status={res.status}): {res.message}")

    new_units = np.zeros(n, dtype=int)
    if m_cand > 0:
        y_sol = np.rint(res.x[:m_cand]).astype(int)
        new_units[supply_idx[cand_local_idx]] = y_sol

    x_sol = np.clip(res.x[m_cand : m_cand + n_pairs], 0.0, 1.0)
    u_sol = np.clip(res.x[m_cand + n_pairs :], 0.0, 1.0)

    # Reconstruct per-municipality weighted average dist/time & primary destination
    served_frac = np.bincount(pair_i, weights=x_sol, minlength=n)
    km_num = np.bincount(pair_i, weights=x_sol * data.dist_km[pair_i, supply_idx[pair_s]], minlength=n)
    min_num = np.bincount(pair_i, weights=x_sol * data.time_min[pair_i, supply_idx[pair_s]], minlength=n)

    # Primary hub = supply site receiving largest flow from i (fallback: nearest open hub)
    total_units = existing + new_units
    open_idx = np.where(total_units > 0)[0]
    nearest_open = open_idx[np.argmin(data.dist_km[:, open_idx], axis=1)]

    assigned_dest = nearest_open.copy()
    best_flow = np.zeros(n, dtype=np.float64)
    nz = np.where(x_sol > 1e-6)[0]
    for idx_p in nz:
        i = pair_i[idx_p]
        val = x_sol[idx_p]
        if val > best_flow[i]:
            best_flow[i] = val
            assigned_dest[i] = supply_idx[pair_s[idx_p]]

    assigned_km = np.where(
        served_frac > 1e-6,
        km_num / np.where(served_frac > 1e-6, served_frac, 1.0),
        data.dist_km[np.arange(n), assigned_dest],
    )
    assigned_min = np.where(
        served_frac > 1e-6,
        min_num / np.where(served_frac > 1e-6, served_frac, 1.0),
        data.time_min[np.arange(n), assigned_dest],
    )

    hub_load_local = np.bincount(pair_s, weights=w[pair_i] * x_sol, minlength=m_sup)
    hub_load = np.zeros(n, dtype=np.float64)
    hub_load[supply_idx] = hub_load_local
    unmet_demand = w * u_sol

    gap = float(getattr(res, "mip_gap", 0.0) or 0.0)
    status = "optimal" if res.status == 0 else "feasible"
    return _build_outputs(
        data, cfg, status, solve_time, gap,
        new_units, assigned_dest, assigned_km, assigned_min, hub_load, unmet_demand,
    )


def _solve_mclp(data: OptimizationProblemData, cfg: OptimizationConfig) -> OptimizationResult:
    """Brownfield Maximal Covering Location Problem (Uncapacitated or Capacitated)."""
    t0 = time.perf_counter()
    n = len(data.cod_ibge_6)
    base_cost = _get_cost_matrix(data, cfg.metric).astype(np.float64)
    w = data.demand.astype(np.float64)
    existing = data.existing_units.astype(int)
    r_max = float(cfg.radius_limit)

    elig_mask = data.eligible_mask.copy()
    if not cfg.allow_expansion_at_existing:
        elig_mask = elig_mask & (existing == 0)

    if not cfg.capacitated:
        # Uncapacitated Brownfield MCLP
        existing_idx = np.where(existing > 0)[0]
        if len(existing_idx) > 0:
            already_cov = base_cost[:, existing_idx].min(axis=1) <= r_max + 1e-9
        else:
            already_cov = np.zeros(n, dtype=bool)

        elig_new_idx = np.where(elig_mask & (existing == 0))[0]
        uncov_idx = np.where(~already_cov)[0]

        if cfg.p_new <= 0 or len(elig_new_idx) == 0 or len(uncov_idx) == 0:
            new_units = np.zeros(n, dtype=int)
            open_idx = existing_idx
            assigned_dest = open_idx[np.argmin(base_cost[:, open_idx], axis=1)]
            assigned_km = data.dist_km[np.arange(n), assigned_dest]
            assigned_min = data.time_min[np.arange(n), assigned_dest]
            hub_load = np.bincount(assigned_dest, weights=w, minlength=n)
            return _build_outputs(
                data, cfg, "optimal", time.perf_counter() - t0, 0.0,
                new_units, assigned_dest, assigned_km, assigned_min, hub_load, np.zeros(n),
            )

        m_cand = len(elig_new_idx)
        m_uncov = len(uncov_idx)
        cov_matrix = base_cost[np.ix_(uncov_idx, elig_new_idx)] <= r_max + 1e-9

        # Variables: [y_0..y_{m_cand-1}, z_0..z_{m_uncov-1}]
        # Maximize sum_u w_u * z_u  <=> minimize -sum_u w_u * z_u
        # Small tie-breaker favoring candidates with higher local population
        n_vars = m_cand + m_uncov
        c = np.zeros(n_vars, dtype=np.float64)
        c[:m_cand] = -1e-6 * (data.populacao[elig_new_idx] / (float(data.populacao.max()) + 1.0))
        c[m_cand:] = -w[uncov_idx]

        integrality = np.zeros(n_vars, dtype=int)
        integrality[:m_cand] = 1
        lb = np.zeros(n_vars, dtype=np.float64)
        ub = np.ones(n_vars, dtype=np.float64)

        # Row 0: sum y_k <= P
        # Rows 1..m_uncov: z_u - sum_{k in N_u} y_k <= 0
        u_rows, k_cols = np.where(cov_matrix)
        n_rows = 1 + m_uncov
        rows_idx = np.concatenate([
            np.zeros(m_cand, dtype=int),
            1 + np.arange(m_uncov, dtype=int),
            1 + u_rows,
        ])
        cols_idx = np.concatenate([
            np.arange(m_cand, dtype=int),
            m_cand + np.arange(m_uncov, dtype=int),
            k_cols,
        ])
        vals = np.concatenate([
            np.ones(m_cand, dtype=np.float64),
            np.ones(m_uncov, dtype=np.float64),
            -np.ones(len(u_rows), dtype=np.float64),
        ])
        A = sparse.csc_matrix((vals, (rows_idx, cols_idx)), shape=(n_rows, n_vars))
        c_lb = np.full(n_rows, -np.inf, dtype=np.float64)
        c_ub = np.concatenate([np.array([float(cfg.p_new)]), np.zeros(m_uncov, dtype=np.float64)])

        res = milp(
            c=c,
            integrality=integrality,
            bounds=Bounds(lb, ub),
            constraints=LinearConstraint(A, c_lb, c_ub),
            options={"time_limit": cfg.time_limit_sec, "mip_rel_gap": cfg.mip_rel_gap},
        )
        solve_time = time.perf_counter() - t0
        if not res.success:
            raise RuntimeError(f"MCLP MILP failed (status={res.status}): {res.message}")

        new_units = np.zeros(n, dtype=int)
        new_units[elig_new_idx] = np.rint(res.x[:m_cand]).astype(int)
        total_units = existing + new_units
        open_idx = np.where(total_units > 0)[0]
        assigned_dest = open_idx[np.argmin(base_cost[:, open_idx], axis=1)]
        assigned_km = data.dist_km[np.arange(n), assigned_dest]
        assigned_min = data.time_min[np.arange(n), assigned_dest]
        hub_load = np.bincount(assigned_dest, weights=w, minlength=n)
        gap = float(getattr(res, "mip_gap", 0.0) or 0.0)
        return _build_outputs(
            data, cfg, "optimal" if res.status == 0 else "feasible", solve_time, gap,
            new_units, assigned_dest, assigned_km, assigned_min, hub_load, np.zeros(n),
        )

    # Capacitated Brownfield MCLP
    cap = float(cfg.capacity_per_unit)
    supply_mask = (existing > 0) | (elig_mask & (cfg.p_new > 0))
    supply_idx = np.where(supply_mask)[0]
    m_sup = len(supply_idx)
    can_add_mask = elig_mask[supply_idx] & (cfg.p_new > 0)
    cand_local_idx = np.where(can_add_mask)[0]
    m_cand = len(cand_local_idx)

    sub_cost = base_cost[:, supply_idx]
    within_r = sub_cost <= r_max + 1e-9
    pair_i, pair_s = np.where(within_r)
    n_pairs = len(pair_i)

    # Variables: [y_0..y_{m_cand-1}, x_0..x_{n_pairs-1}]
    # Maximize sum w_i * (1 - eps * d_is / (r_max + 1)) * x_is
    n_vars = m_cand + n_pairs
    c = np.zeros(n_vars, dtype=np.float64)
    eps = 1e-3
    c[m_cand:] = -w[pair_i] * (1.0 - eps * (sub_cost[pair_i, pair_s] / (r_max + 1.0)))

    integrality = np.zeros(n_vars, dtype=int)
    integrality[:m_cand] = 1
    lb = np.zeros(n_vars, dtype=np.float64)
    ub = np.ones(n_vars, dtype=np.float64)
    if m_cand > 0:
        ub[:m_cand] = float(min(cfg.max_new_per_municipality, max(cfg.p_new, 0)))

    # Constraints:
    # 0: sum y_k <= P
    # 1..n: sum_{s in N_i} x_{is} <= 1
    # 1+n..1+n+m_sup-1: sum_{i} w_i x_{is} - C * y_{k(s)} <= C * E_s
    # Strong linking cuts for new sites (E_s == 0): x_{is} - y_{k(s)} <= 0
    sup_to_cand = np.full(m_sup, -1, dtype=int)
    if m_cand > 0:
        sup_to_cand[cand_local_idx] = np.arange(m_cand, dtype=int)
    new_only_sup = (existing[supply_idx] == 0) & (sup_to_cand >= 0)
    link_pair_idx = np.where(new_only_sup[pair_s])[0] if n_pairs > 0 else np.array([], dtype=int)
    n_links = len(link_pair_idx)

    n_rows = 1 + n + m_sup + n_links
    row_parts, col_parts, val_parts = [], [], []
    if m_cand > 0:
        row_parts.append(np.zeros(m_cand, dtype=int))
        col_parts.append(np.arange(m_cand, dtype=int))
        val_parts.append(np.ones(m_cand, dtype=np.float64))

    if n_pairs > 0:
        row_parts.append(1 + pair_i)
        col_parts.append(m_cand + np.arange(n_pairs, dtype=int))
        val_parts.append(np.ones(n_pairs, dtype=np.float64))

        row_parts.append(1 + n + pair_s)
        col_parts.append(m_cand + np.arange(n_pairs, dtype=int))
        val_parts.append(w[pair_i])

    if m_cand > 0:
        row_parts.append(1 + n + cand_local_idx)
        col_parts.append(np.arange(m_cand, dtype=int))
        val_parts.append(np.full(m_cand, -cap, dtype=np.float64))

    if n_links > 0:
        link_rows = 1 + n + m_sup + np.arange(n_links, dtype=int)
        row_parts.append(link_rows)
        col_parts.append(m_cand + link_pair_idx)
        val_parts.append(np.ones(n_links, dtype=np.float64))

        row_parts.append(link_rows)
        col_parts.append(sup_to_cand[pair_s[link_pair_idx]])
        val_parts.append(-np.ones(n_links, dtype=np.float64))

    A = sparse.csc_matrix(
        (np.concatenate(val_parts), (np.concatenate(row_parts), np.concatenate(col_parts))),
        shape=(n_rows, n_vars),
    )
    c_lb = np.full(n_rows, -np.inf, dtype=np.float64)
    c_ub = np.concatenate([
        np.array([float(cfg.p_new)]),
        np.ones(n, dtype=np.float64),
        cap * existing[supply_idx].astype(np.float64),
        np.zeros(n_links, dtype=np.float64),
    ])

    res = milp(
        c=c,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(A, c_lb, c_ub),
        options={"time_limit": cfg.time_limit_sec, "mip_rel_gap": cfg.mip_rel_gap},
    )
    solve_time = time.perf_counter() - t0
    if res.x is None:
        raise RuntimeError(f"Capacitated MCLP MILP failed (status={res.status}): {res.message}")

    new_units = np.zeros(n, dtype=int)
    if m_cand > 0:
        new_units[supply_idx[cand_local_idx]] = np.rint(res.x[:m_cand]).astype(int)

    x_sol = np.clip(res.x[m_cand:], 0.0, 1.0)
    total_units = existing + new_units
    open_idx = np.where(total_units > 0)[0]
    nearest_open = open_idx[np.argmin(base_cost[:, open_idx], axis=1)]

    served_frac = np.bincount(pair_i, weights=x_sol, minlength=n) if n_pairs > 0 else np.zeros(n)
    km_num = (
        np.bincount(pair_i, weights=x_sol * data.dist_km[pair_i, supply_idx[pair_s]], minlength=n)
        if n_pairs > 0
        else np.zeros(n)
    )
    min_num = (
        np.bincount(pair_i, weights=x_sol * data.time_min[pair_i, supply_idx[pair_s]], minlength=n)
        if n_pairs > 0
        else np.zeros(n)
    )

    assigned_dest = nearest_open.copy()
    best_flow = np.zeros(n, dtype=np.float64)
    for idx_p in np.where(x_sol > 1e-6)[0]:
        i = pair_i[idx_p]
        val = x_sol[idx_p]
        if val > best_flow[i]:
            best_flow[i] = val
            assigned_dest[i] = supply_idx[pair_s[idx_p]]

    # For uncovered municipalities (outside radius), report distance to nearest open hub
    assigned_km = np.where(
        served_frac > 1e-6,
        km_num / np.where(served_frac > 1e-6, served_frac, 1.0),
        data.dist_km[np.arange(n), assigned_dest],
    )
    assigned_min = np.where(
        served_frac > 1e-6,
        min_num / np.where(served_frac > 1e-6, served_frac, 1.0),
        data.time_min[np.arange(n), assigned_dest],
    )
    hub_load_local = (
        np.bincount(pair_s, weights=w[pair_i] * x_sol, minlength=m_sup)
        if n_pairs > 0
        else np.zeros(m_sup)
    )
    hub_load = np.zeros(n, dtype=np.float64)
    hub_load[supply_idx] = hub_load_local
    unmet_demand = w * np.maximum(0.0, 1.0 - served_frac)

    gap = float(getattr(res, "mip_gap", 0.0) or 0.0)
    return _build_outputs(
        data, cfg, "optimal" if res.status == 0 else "feasible", solve_time, gap,
        new_units, assigned_dest, assigned_km, assigned_min, hub_load, unmet_demand,
    )


def solve_location_model(
    data: OptimizationProblemData, cfg: OptimizationConfig
) -> OptimizationResult:
    """Dispatch and solve the configured Brownfield MILP model."""
    if cfg.model_type == "mclp":
        return _solve_mclp(data, cfg)
    if cfg.model_type in ("p_median", "hybrid"):
        if cfg.capacitated:
            return _solve_capacitated_p_median(data, cfg)
        return _solve_uncapacitated_p_median(data, cfg)
    raise ValueError(f"Unsupported model_type: {cfg.model_type}")


def compute_comparison_gains(
    baseline: OptimizationResult, optimized: OptimizationResult
) -> dict[str, float]:
    """Compute Before vs. After executive gains between P=0 baseline and optimized result."""
    b, o = baseline.kpis, optimized.kpis
    km_saved_per_patient = b["avg_dist_km_demand"] - o["avg_dist_km_demand"]
    km_saved_pct = (
        100.0 * km_saved_per_patient / b["avg_dist_km_demand"]
        if b["avg_dist_km_demand"] > 0
        else 0.0
    )
    min_saved_per_patient = b["avg_time_min_demand"] - o["avg_time_min_demand"]
    return {
        "km_saved_per_patient": km_saved_per_patient,
        "km_saved_pct": km_saved_pct,
        "min_saved_per_patient": min_saved_per_patient,
        "annual_km_saved_roundtrip": b["annual_patient_km_roundtrip"] - o["annual_patient_km_roundtrip"],
        "annual_hours_saved_roundtrip": b.get("annual_patient_hours_roundtrip", 0.0) - o.get("annual_patient_hours_roundtrip", 0.0),
        "pop_newly_covered_geo": o["pop_covered_geo"] - b["pop_covered_geo"],
        "pop_coverage_gain_geo_pp": o["pop_covered_geo_pct"] - b["pop_covered_geo_pct"],
        "pop_newly_covered_assigned": o["pop_covered_assigned"] - b["pop_covered_assigned"],
        "pop_coverage_gain_assigned_pp": o["pop_covered_assigned_pct"] - b["pop_covered_assigned_pct"],
        "unmet_demand_reduction": b["unmet_demand"] - o["unmet_demand"],
    }


def compute_sensitivity_curve(
    data: OptimizationProblemData,
    base_cfg: OptimizationConfig,
    p_values: list[int],
) -> pd.DataFrame:
    """Run the model across multiple values of P to trace the marginal return curve."""
    rows = []
    for p in p_values:
        cfg_p = OptimizationConfig(
            model_type=base_cfg.model_type,
            p_new=p,
            metric=base_cfg.metric,
            radius_limit=base_cfg.radius_limit,
            capacitated=base_cfg.capacitated,
            capacity_per_unit=base_cfg.capacity_per_unit,
            max_new_per_municipality=base_cfg.max_new_per_municipality,
            allow_expansion_at_existing=base_cfg.allow_expansion_at_existing,
            hybrid_equity_weight=base_cfg.hybrid_equity_weight,
            hybrid_excess_penalty=base_cfg.hybrid_excess_penalty,
            time_limit_sec=base_cfg.time_limit_sec,
            mip_rel_gap=base_cfg.mip_rel_gap,
            nearest_k_candidates=base_cfg.nearest_k_candidates,
        )
        res = solve_location_model(data, cfg_p)
        rows.append(
            {
                "p_new": p,
                "model_type": base_cfg.model_type,
                "avg_dist_km_demand": res.kpis["avg_dist_km_demand"],
                "avg_time_min_demand": res.kpis["avg_time_min_demand"],
                "pop_covered_geo_pct": res.kpis["pop_covered_geo_pct"],
                "pop_covered_assigned_pct": res.kpis["pop_covered_assigned_pct"],
                "unmet_demand_pct": res.kpis["unmet_demand_pct"],
                "annual_patient_km_roundtrip": res.kpis["annual_patient_km_roundtrip"],
                "solve_time_sec": res.solve_time_sec,
            }
        )
    return pd.DataFrame(rows)
