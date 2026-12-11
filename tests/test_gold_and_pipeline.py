"""Integration tests validating the real Gold dataset (RS — Tomógrafo) and end-to-end MILP solving."""

from __future__ import annotations

import numpy as np
import pytest

from src.analytics.diagnostics import (
    build_problem_data,
    compute_as_is_diagnostics,
    load_gold_bundle,
)
from src.config import DATA_GOLD
from src.optimization.models import (
    OptimizationConfig,
    compute_comparison_gains,
    solve_location_model,
)

GOLD_READY = (DATA_GOLD / "gold_municipios_RS_tomografo.parquet").exists()


@pytest.mark.skipif(not GOLD_READY, reason="Gold RS dataset not generated yet")
def test_gold_rs_integrity() -> None:
    bundle = load_gold_bundle("RS", "tomografo")
    df = bundle.df_mun

    assert len(df) == 497
    assert df["cod_ibge_6"].nunique() == 497
    assert df["populacao"].sum() > 10_000_000
    assert df["equipamentos_sus_uso"].sum() > 150
    assert (df["equipamentos_sus_uso"] > 0).sum() > 50

    # Matrix sanity checks
    assert bundle.dist_km.shape == (497, 497)
    assert not np.isnan(bundle.dist_km).any()
    assert not np.isnan(bundle.time_min).any()
    np.testing.assert_allclose(np.diag(bundle.dist_km), 0.0, atol=1e-6)
    assert bundle.dist_km.max() > 400.0  # RS spans > 700 km

    diag = compute_as_is_diagnostics(bundle, radius_km=60.0)
    assert 0.0 < diag["summary"]["pop_coberta_pct"] < 100.0
    assert diag["summary"]["total_realized_exams_12m"] > 100_000


@pytest.mark.skipif(not GOLD_READY, reason="Gold RS dataset not generated yet")
def test_real_rs_milp_p_median_and_mclp() -> None:
    bundle = load_gold_bundle("RS", "tomografo")
    problem = build_problem_data(bundle, demand_mode="hibrida", eligibility_mode="infra_cnes")
    cap = float(bundle.metadata["recommended_capacity_per_unit"])

    # Uncapacitated p-Median (P=5)
    base_u = solve_location_model(
        problem, OptimizationConfig(model_type="p_median", p_new=0, capacitated=False)
    )
    opt_u = solve_location_model(
        problem, OptimizationConfig(model_type="p_median", p_new=5, capacitated=False)
    )
    gains_u = compute_comparison_gains(base_u, opt_u)
    assert opt_u.new_units.sum() == 5
    assert gains_u["km_saved_per_patient"] > 0
    assert opt_u.solve_time_sec < 10.0

    # Capacitated p-Median (P=5)
    opt_c = solve_location_model(
        problem,
        OptimizationConfig(
            model_type="p_median",
            p_new=5,
            capacitated=True,
            capacity_per_unit=cap,
            nearest_k_candidates=20,
        ),
    )
    assert opt_c.new_units.sum() <= 5
    assert np.all(opt_c.hub_load <= opt_c.total_units * cap + 1e-3)
    assert opt_c.solve_time_sec < 15.0

    # Capacitated MCLP (P=5, 60 km)
    opt_mclp = solve_location_model(
        problem,
        OptimizationConfig(
            model_type="mclp",
            p_new=5,
            radius_limit=60.0,
            capacitated=True,
            capacity_per_unit=cap,
        ),
    )
    assert opt_mclp.new_units.sum() <= 5
    assert opt_mclp.kpis["pop_covered_geo_pct"] >= base_u.kpis["pop_covered_geo_pct"] - 1e-4
    assert opt_mclp.solve_time_sec < 15.0
