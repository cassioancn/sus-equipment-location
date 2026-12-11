"""Unit tests for the MILP Operations Research optimization models.

Validates mathematical correctness on small synthetic instances with analytically known
global optima, plus capacity, eligibility, safeguard, and monotonicity invariants.
"""

from __future__ import annotations

import numpy as np
import pytest

from src.optimization.models import (
    OptimizationConfig,
    OptimizationProblemData,
    compute_comparison_gains,
    compute_sensitivity_curve,
    solve_location_model,
)


def _line_network() -> OptimizationProblemData:
    """5 cities along a highway at positions 0, 20, 100, 120, 140 km.

    - City 0 already has 1 existing equipment (E_0 = 1).
    - Cities 2, 3, 4 form a distant cluster (>= 100 km from City 0).
    - With P=1 new equipment and radius=30 km, placing it at City 3 (pos 120)
      covers Cities 2, 3, and 4 (distances 20, 0, 20 <= 30) and minimizes total distance!
    """
    pos = np.array([0.0, 20.0, 100.0, 120.0, 140.0])
    dist = np.abs(pos[:, None] - pos[None, :])
    time_min = dist * 1.0  # 60 km/h -> 1 min/km
    return OptimizationProblemData(
        cod_ibge_6=np.array(["430001", "430002", "430003", "430004", "430005"]),
        nomes=np.array(["Alfa", "Beta", "Gama", "Delta", "Epsilon"]),
        populacao=np.array([50000, 30000, 40000, 40000, 40000], dtype=np.int64),
        demand=np.array([500.0, 300.0, 400.0, 400.0, 400.0]),
        existing_units=np.array([1, 0, 0, 0, 0], dtype=int),
        eligible_mask=np.array([True, True, True, True, True], dtype=bool),
        dist_km=dist,
        time_min=time_min,
    )


def test_uncapacitated_p_median_exact_optimum() -> None:
    data = _line_network()
    cfg = OptimizationConfig(model_type="p_median", p_new=1, capacitated=False, radius_limit=30.0)
    res = solve_location_model(data, cfg)

    assert res.status == "optimal"
    # City 3 (Delta, pos 120) is the exact analytical 1-median for the eastern cluster
    assert res.new_units.tolist() == [0, 0, 0, 1, 0]
    # Expected distances: [0, 20, 20, 0, 20]
    np.testing.assert_allclose(res.assigned_dist_km, [0.0, 20.0, 20.0, 0.0, 20.0], atol=1e-6)
    # All 5 cities now within 30 km -> 100% covered
    assert res.kpis["pop_covered_geo_pct"] == pytest.approx(100.0)


def test_capacitated_p_median_respects_capacity_and_expands_hub() -> None:
    data = _line_network()
    # Total demand = 2000; each unit has capacity 1200 -> 1 existing + 1 new = 2400 >= 2000
    cfg = OptimizationConfig(
        model_type="p_median",
        p_new=1,
        capacitated=True,
        capacity_per_unit=1200.0,
        radius_limit=30.0,
    )
    res = solve_location_model(data, cfg)

    assert res.status == "optimal"
    assert res.new_units.tolist() == [0, 0, 0, 1, 0]
    assert res.kpis["unmet_demand"] == pytest.approx(0.0, abs=1e-5)
    # Hub 0 load = 500 + 300 = 800 <= 1200; Hub 3 load = 400 + 400 + 400 = 1200 <= 1200
    assert res.hub_load[0] == pytest.approx(800.0, abs=1e-5)
    assert res.hub_load[3] == pytest.approx(1200.0, abs=1e-5)
    assert np.all(res.hub_load <= res.total_units * cfg.capacity_per_unit + 1e-5)


def test_capacitated_p_median_unmet_demand_safeguard() -> None:
    data = _line_network()
    # Total demand = 2000; capacity_per_unit = 500 with 1 existing + 1 new = 1000 max served
    cfg = OptimizationConfig(
        model_type="p_median",
        p_new=1,
        capacitated=True,
        capacity_per_unit=500.0,
        radius_limit=30.0,
    )
    res = solve_location_model(data, cfg)

    assert res.status == "optimal"
    # Should serve exactly 1000 and leave 1000 unmet, without crashing or violating capacity
    assert res.kpis["unmet_demand"] == pytest.approx(1000.0, abs=1e-4)
    assert np.all(res.hub_load <= res.total_units * cfg.capacity_per_unit + 1e-5)


def test_mclp_uncapacitated_and_capacitated() -> None:
    data = _line_network()
    cfg_u = OptimizationConfig(model_type="mclp", p_new=1, capacitated=False, radius_limit=25.0)
    res_u = solve_location_model(data, cfg_u)
    assert res_u.new_units.tolist() == [0, 0, 0, 1, 0]
    assert res_u.kpis["pop_covered_geo_pct"] == pytest.approx(100.0)

    cfg_c = OptimizationConfig(
        model_type="mclp", p_new=1, capacitated=True, capacity_per_unit=1200.0, radius_limit=25.0
    )
    res_c = solve_location_model(data, cfg_c)
    assert res_c.new_units.tolist() == [0, 0, 0, 1, 0]
    assert res_c.kpis["demand_covered_pct"] == pytest.approx(100.0)
    assert np.all(res_c.hub_load <= res_c.total_units * cfg_c.capacity_per_unit + 1e-5)


def test_eligibility_constraint_blocks_ineligible_city() -> None:
    data = _line_network()
    # Mark Delta (idx 3) as ineligible -> solver must pick Gama (2) or Epsilon (4)
    data.eligible_mask[3] = False
    cfg = OptimizationConfig(model_type="p_median", p_new=1, capacitated=False, radius_limit=30.0)
    res = solve_location_model(data, cfg)
    assert res.new_units[3] == 0
    assert res.new_units.sum() == 1


def test_hybrid_and_sensitivity_monotonicity() -> None:
    data = _line_network()
    base_cfg = OptimizationConfig(
        model_type="hybrid", p_new=0, capacitated=False, radius_limit=25.0, hybrid_equity_weight=0.6
    )
    df_sens = compute_sensitivity_curve(data, base_cfg, [0, 1, 2, 3])
    # Average distance must be monotonically non-increasing as P grows
    dists = df_sens["avg_dist_km_demand"].to_numpy()
    assert np.all(np.diff(dists) <= 1e-6)
    # Coverage must be monotonically non-decreasing as P grows
    covs = df_sens["pop_covered_geo_pct"].to_numpy()
    assert np.all(np.diff(covs) >= -1e-6)

    res0 = solve_location_model(data, OptimizationConfig(model_type="p_median", p_new=0, capacitated=False))
    res1 = solve_location_model(data, OptimizationConfig(model_type="p_median", p_new=1, capacitated=False))
    gains = compute_comparison_gains(res0, res1)
    assert gains["km_saved_per_patient"] > 0
    assert gains["annual_km_saved_roundtrip"] > 0
