"""Build the Gold analytical layer in DuckDB + Parquet for diagnostics, optimization, and Streamlit.

Joins Silver tables:
  - IBGE municipalities (Census 2022 population + urban seat coordinates + GeoJSON)
  - CNES EQ (SUS medical equipment inventory)
  - CNES ST (health establishments for candidate eligibility)
  - SIA PA (12-month real Origin-Destination outpatient production)
  - OSRM road distance & travel time matrix (N x N)

Produces self-contained, lightweight files in `data/gold/` ready for Streamlit Cloud deploy.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from src.config import (
    DATA_GOLD,
    DATA_RAW,
    DATA_SILVER,
    DEFAULT_EQUIPMENT,
    DEFAULT_UF,
    DUCKDB_PATH,
    EQUIPMENT_PROFILES,
)

logger = logging.getLogger(__name__)


def build_gold_layer(
    uf: str = DEFAULT_UF,
    equipment_key: str = DEFAULT_EQUIPMENT,
) -> dict[str, Any]:
    """Build Gold Parquet tables, DuckDB views/tables, and metadata JSON."""
    uf = uf.upper()
    if equipment_key not in EQUIPMENT_PROFILES:
        raise ValueError(f"Unknown equipment_key: {equipment_key}")
    profile = EQUIPMENT_PROFILES[equipment_key]

    ibge_path = DATA_SILVER / f"ibge_municipios_{uf}.parquet"
    cnes_eq_path = DATA_SILVER / f"cnes_eq_{uf}.parquet"
    cnes_st_path = DATA_SILVER / f"cnes_st_{uf}.parquet"
    sia_path = DATA_SILVER / f"sia_pa_od_{uf}.parquet"
    osrm_path = DATA_SILVER / f"osrm_matrix_{uf}.parquet"
    malha_src = DATA_RAW / "ibge" / f"malha_{uf}.geojson"

    for p in (ibge_path, cnes_eq_path, cnes_st_path, sia_path, osrm_path):
        if not p.exists():
            raise FileNotFoundError(f"Required Silver file missing: {p}")

    logger.info("Building Gold layer for UF=%s, equipment=%s...", uf, equipment_key)
    con = duckdb.connect(str(DUCKDB_PATH))

    try:
        # Register Silver Parquet files as DuckDB tables
        con.execute(f"CREATE OR REPLACE TABLE silver_ibge AS SELECT * FROM read_parquet('{ibge_path.as_posix()}')")
        con.execute(f"CREATE OR REPLACE TABLE silver_cnes_eq AS SELECT * FROM read_parquet('{cnes_eq_path.as_posix()}')")
        con.execute(f"CREATE OR REPLACE TABLE silver_cnes_st AS SELECT * FROM read_parquet('{cnes_st_path.as_posix()}')")
        con.execute(f"CREATE OR REPLACE TABLE silver_sia_od AS SELECT * FROM read_parquet('{sia_path.as_posix()}')")
        con.execute(f"CREATE OR REPLACE TABLE silver_osrm AS SELECT * FROM read_parquet('{osrm_path.as_posix()}')")

        # Equipment filter SQL
        tipequip_filter = (
            f"AND tipequip = '{profile.cnes_tipequip}'" if profile.cnes_tipequip else ""
        )
        codequips_sql = ", ".join(f"'{c}'" for c in profile.cnes_codequips)
        hosp_types_sql = ", ".join(f"'{t}'" for t in profile.min_hospital_types)

        # 1. Aggregate CNES Equipment by municipality
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE agg_eq AS
            SELECT
                cod_ibge_6,
                SUM(CASE WHEN ind_sus = 1 THEN qt_exist ELSE 0 END)::INT AS equipamentos_sus_exist,
                SUM(CASE WHEN ind_sus = 1 THEN qt_uso ELSE 0 END)::INT AS equipamentos_sus_uso,
                SUM(CASE WHEN ind_sus = 0 THEN qt_uso ELSE 0 END)::INT AS equipamentos_nao_sus_uso,
                COUNT(DISTINCT CASE WHEN ind_sus = 1 AND qt_uso > 0 THEN cnes END)::INT AS estabelecimentos_com_equip_sus
            FROM silver_cnes_eq
            WHERE codequip IN ({codequips_sql})
              {tipequip_filter}
            GROUP BY cod_ibge_6
            """
        )

        # 2. Aggregate CNES Establishments (infrastructure eligibility)
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE agg_st AS
            SELECT
                cod_ibge_6,
                COUNT(DISTINCT CASE WHEN vinc_sus = 1 THEN cnes END)::INT AS n_estabelecimentos_sus,
                COUNT(DISTINCT CASE WHEN vinc_sus = 1 AND tp_unid IN ({hosp_types_sql}) THEN cnes END)::INT AS n_estabelecimentos_elegiveis,
                COALESCE(SUM(CASE WHEN vinc_sus = 1 THEN leitos_sus_aprox ELSE 0 END), 0)::INT AS leitos_sus_aprox
            FROM silver_cnes_st
            GROUP BY cod_ibge_6
            """
        )

        # 3. Aggregate SIA-PA Origin-Destination flows for the target procedure prefix
        # Keep only flows whose origin and destination are within the target state (IBGE universe)
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE sia_filtered AS
            SELECT
                s.origem_ibge_6,
                s.destino_ibge_6,
                SUM(s.qtd_aprovada)::BIGINT AS qtd_aprovada,
                SUM(s.qtd_produzida)::BIGINT AS qtd_produzida,
                SUM(s.val_aprovado)::DOUBLE AS val_aprovado
            FROM silver_sia_od s
            INNER JOIN silver_ibge o ON s.origem_ibge_6 = o.cod_ibge_6
            INNER JOIN silver_ibge d ON s.destino_ibge_6 = d.cod_ibge_6
            WHERE s.pa_proc_id LIKE '{profile.sia_proc_prefix}%'
              AND s.qtd_aprovada > 0
            GROUP BY s.origem_ibge_6, s.destino_ibge_6
            """
        )

        # Enriched real flows (Gold table for PyDeck ArcLayer & As-Is diagnostics)
        con.execute(
            """
            CREATE OR REPLACE TABLE gold_fluxos_reais AS
            SELECT
                f.origem_ibge_6,
                o.nome_municipio AS origem_nome,
                o.lat AS origem_lat,
                o.lon AS origem_lon,
                f.destino_ibge_6,
                d.nome_municipio AS destino_nome,
                d.lat AS destino_lat,
                d.lon AS destino_lon,
                f.qtd_aprovada,
                f.qtd_produzida,
                f.val_aprovado,
                m.distancia_km,
                m.tempo_min,
                (2.0 * f.qtd_aprovada * m.distancia_km) AS paciente_km_ida_volta,
                (f.origem_ibge_6 <> f.destino_ibge_6) AS fluxo_intermunicipal
            FROM sia_filtered f
            INNER JOIN silver_ibge o ON f.origem_ibge_6 = o.cod_ibge_6
            INNER JOIN silver_ibge d ON f.destino_ibge_6 = d.cod_ibge_6
            INNER JOIN silver_osrm m
                ON f.origem_ibge_6 = m.origem_ibge_6
               AND f.destino_ibge_6 = m.destino_ibge_6
            ORDER BY f.qtd_aprovada DESC
            """
        )

        # Realized demand by origin & realized production by destination
        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE agg_sia_origem AS
            SELECT
                origem_ibge_6 AS cod_ibge_6,
                SUM(qtd_aprovada)::BIGINT AS exames_realizados_origem,
                SUM(qtd_aprovada * distancia_km) / NULLIF(SUM(qtd_aprovada), 0) AS dist_media_real_sia_km,
                SUM(qtd_aprovada * tempo_min) / NULLIF(SUM(qtd_aprovada), 0) AS tempo_medio_real_sia_min,
                SUM(CASE WHEN fluxo_intermunicipal THEN qtd_aprovada ELSE 0 END)::BIGINT AS exames_fora_domicilio
            FROM gold_fluxos_reais
            GROUP BY origem_ibge_6
            """
        )

        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE agg_sia_destino AS
            SELECT
                destino_ibge_6 AS cod_ibge_6,
                SUM(qtd_aprovada)::BIGINT AS exames_realizados_destino,
                SUM(CASE WHEN fluxo_intermunicipal THEN qtd_aprovada ELSE 0 END)::BIGINT AS exames_recebidos_externos
            FROM gold_fluxos_reais
            GROUP BY destino_ibge_6
            """
        )

        # Nearest existing pole (geographic As-Is accessibility)
        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE nearest_polo AS
            SELECT
                origem_ibge_6 AS cod_ibge_6,
                destino_ibge_6 AS polo_atual_ibge_6,
                distancia_km AS dist_polo_atual_km,
                tempo_min AS tempo_polo_atual_min
            FROM (
                SELECT
                    m.origem_ibge_6,
                    m.destino_ibge_6,
                    m.distancia_km,
                    m.tempo_min,
                    ROW_NUMBER() OVER (
                        PARTITION BY m.origem_ibge_6
                        ORDER BY m.distancia_km ASC, m.tempo_min ASC, m.destino_ibge_6 ASC
                    ) AS rn
                FROM silver_osrm m
                INNER JOIN agg_eq e
                    ON m.destino_ibge_6 = e.cod_ibge_6
                WHERE e.equipamentos_sus_uso > 0
            )
            WHERE rn = 1
            """
        )

        # State-level reference rate (annual exams per inhabitant)
        rate_row = con.execute(
            """
            SELECT
                COALESCE(SUM(o.exames_realizados_origem), 0)::DOUBLE AS total_exames,
                SUM(i.populacao)::DOUBLE AS total_pop
            FROM silver_ibge i
            LEFT JOIN agg_sia_origem o ON i.cod_ibge_6 = o.cod_ibge_6
            """
        ).fetchone()
        total_exames = float(rate_row[0] or 0.0)
        total_pop = float(rate_row[1] or 1.0)
        state_rate_per_hab = total_exames / total_pop if total_exames > 0 else 0.03

        # Consolidate Gold Municipalities table
        con.execute(
            f"""
            CREATE OR REPLACE TABLE gold_municipios AS
            SELECT
                i.cod_ibge_7,
                i.cod_ibge_6,
                i.uf,
                i.nome_municipio,
                i.microrregiao,
                i.mesorregiao,
                i.regiao_imediata,
                i.regiao_intermediaria,
                i.populacao,
                i.lat,
                i.lon,
                COALESCE(e.equipamentos_sus_exist, 0) AS equipamentos_sus_exist,
                COALESCE(e.equipamentos_sus_uso, 0) AS equipamentos_sus_uso,
                COALESCE(e.equipamentos_nao_sus_uso, 0) AS equipamentos_nao_sus_uso,
                COALESCE(e.estabelecimentos_com_equip_sus, 0) AS estabelecimentos_com_equip_sus,
                COALESCE(st.n_estabelecimentos_sus, 0) AS n_estabelecimentos_sus,
                COALESCE(st.n_estabelecimentos_elegiveis, 0) AS n_estabelecimentos_elegiveis,
                COALESCE(st.leitos_sus_aprox, 0) AS leitos_sus_aprox,
                (COALESCE(st.n_estabelecimentos_elegiveis, 0) > 0 OR COALESCE(e.equipamentos_sus_uso, 0) > 0) AS elegivel_infra,
                COALESCE(so.exames_realizados_origem, 0) AS exames_realizados_origem,
                COALESCE(sd.exames_realizados_destino, 0) AS exames_realizados_destino,
                COALESCE(so.exames_fora_domicilio, 0) AS exames_fora_domicilio,
                COALESCE(sd.exames_recebidos_externos, 0) AS exames_recebidos_externos,
                ROUND(1000.0 * COALESCE(so.exames_realizados_origem, 0) / NULLIF(i.populacao, 0), 2) AS taxa_exames_1000_hab,
                (i.populacao * {state_rate_per_hab}) AS demanda_populacional,
                GREATEST(
                    COALESCE(so.exames_realizados_origem, 0)::DOUBLE,
                    0.70 * (i.populacao * {state_rate_per_hab})
                ) AS demanda_hibrida,
                np.polo_atual_ibge_6,
                polo_i.nome_municipio AS polo_atual_nome,
                np.dist_polo_atual_km,
                np.tempo_polo_atual_min,
                COALESCE(so.dist_media_real_sia_km, np.dist_polo_atual_km) AS dist_media_real_sia_km,
                COALESCE(so.tempo_medio_real_sia_min, np.tempo_polo_atual_min) AS tempo_medio_real_sia_min,
                (np.dist_polo_atual_km > {profile.default_radius_km}) AS deserto_assistencial_padrao
            FROM silver_ibge i
            LEFT JOIN agg_eq e ON i.cod_ibge_6 = e.cod_ibge_6
            LEFT JOIN agg_st st ON i.cod_ibge_6 = st.cod_ibge_6
            LEFT JOIN agg_sia_origem so ON i.cod_ibge_6 = so.cod_ibge_6
            LEFT JOIN agg_sia_destino sd ON i.cod_ibge_6 = sd.cod_ibge_6
            LEFT JOIN nearest_polo np ON i.cod_ibge_6 = np.cod_ibge_6
            LEFT JOIN silver_ibge polo_i ON np.polo_atual_ibge_6 = polo_i.cod_ibge_6
            ORDER BY i.cod_ibge_6
            """
        )

        # Export Gold Parquet files
        gold_mun_path = DATA_GOLD / f"gold_municipios_{uf}_{equipment_key}.parquet"
        gold_flux_path = DATA_GOLD / f"gold_fluxos_reais_{uf}_{equipment_key}.parquet"
        gold_mat_path = DATA_GOLD / f"gold_matrix_{uf}.parquet"
        gold_malha_path = DATA_GOLD / f"gold_malha_{uf}.geojson"
        gold_meta_path = DATA_GOLD / f"gold_metadata_{uf}_{equipment_key}.json"

        con.execute(f"COPY gold_municipios TO '{gold_mun_path.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        con.execute(f"COPY gold_fluxos_reais TO '{gold_flux_path.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")

        # Copy lean OSRM matrix & GeoJSON into Gold so Gold is 100% deploy-ready
        shutil.copy2(osrm_path, gold_mat_path)
        if malha_src.exists():
            shutil.copy2(malha_src, gold_malha_path)

        df_mun = con.execute("SELECT * FROM gold_municipios").df()
        df_flux = con.execute("SELECT * FROM gold_fluxos_reais").df()
        osrm_stats = con.execute(
            "SELECT COUNT(*)::BIGINT, SUM(CASE WHEN is_fallback THEN 1 ELSE 0 END)::BIGINT FROM silver_osrm"
        ).fetchone()

        # Empirical capacity calibration: P75 of annual exams per active SUS equipment among producing hubs
        hubs_prod = df_mun[(df_mun["equipamentos_sus_uso"] > 0) & (df_mun["exames_realizados_destino"] > 0)].copy()
        if len(hubs_prod) > 0:
            prod_per_unit = hubs_prod["exames_realizados_destino"] / hubs_prod["equipamentos_sus_uso"]
            cap_p50 = float(np.percentile(prod_per_unit, 50))
            cap_p75 = float(np.percentile(prod_per_unit, 75))
            cap_mean = float(hubs_prod["exames_realizados_destino"].sum() / hubs_prod["equipamentos_sus_uso"].sum())
        else:
            cap_p50, cap_p75, cap_mean = 4000.0, 6000.0, 5000.0

        # Ensure recommended capacity can cover at least a realistic margin
        recommended_cap = round(max(cap_p75, cap_mean * 1.15), -2)

        # Read source competence metadata if available
        cnes_meta_file = DATA_SILVER / f"cnes_eq_{uf}.meta.txt"
        sia_meta_file = DATA_SILVER / f"sia_pa_od_{uf}.meta.txt"
        cnes_comp = cnes_meta_file.read_text(encoding="utf-8").strip() if cnes_meta_file.exists() else "N/A"
        sia_comps = (
            sia_meta_file.read_text(encoding="utf-8").strip().splitlines()
            if sia_meta_file.exists()
            else []
        )

        # Realized SIA weighted average travel metrics
        tot_flux_exams = float(df_flux["qtd_aprovada"].sum())
        real_avg_km = (
            float((df_flux["qtd_aprovada"] * df_flux["distancia_km"]).sum() / tot_flux_exams)
            if tot_flux_exams > 0
            else 0.0
        )
        real_avg_min = (
            float((df_flux["qtd_aprovada"] * df_flux["tempo_min"]).sum() / tot_flux_exams)
            if tot_flux_exams > 0
            else 0.0
        )
        inter_exams = float(df_flux.loc[df_flux["fluxo_intermunicipal"], "qtd_aprovada"].sum())
        inter_avg_km = (
            float(
                (
                    df_flux.loc[df_flux["fluxo_intermunicipal"], "qtd_aprovada"]
                    * df_flux.loc[df_flux["fluxo_intermunicipal"], "distancia_km"]
                ).sum()
                / inter_exams
            )
            if inter_exams > 0
            else 0.0
        )

        metadata = {
            "uf": uf,
            "equipment_key": equipment_key,
            "equipment_display_name": profile.display_name,
            "cnes_codequips": list(profile.cnes_codequips),
            "cnes_tipequip": profile.cnes_tipequip,
            "sia_proc_prefix": profile.sia_proc_prefix,
            "cnes_competence": cnes_comp,
            "sia_competences": sia_comps,
            "n_municipalities": int(len(df_mun)),
            "total_population": int(df_mun["populacao"].sum()),
            "total_existing_sus_units": int(df_mun["equipamentos_sus_uso"].sum()),
            "n_hubs_with_sus_units": int((df_mun["equipamentos_sus_uso"] > 0).sum()),
            "n_eligible_infra_municipalities": int(df_mun["elegivel_infra"].sum()),
            "total_realized_exams_12m": int(tot_flux_exams),
            "intermunicipal_exams_pct": round(100.0 * inter_exams / tot_flux_exams, 2) if tot_flux_exams > 0 else 0.0,
            "real_sia_avg_km": round(real_avg_km, 2),
            "real_sia_avg_min": round(real_avg_min, 2),
            "real_sia_intermunicipal_avg_km": round(inter_avg_km, 2),
            "state_rate_per_1000_hab": round(state_rate_per_hab * 1000.0, 2),
            "empirical_capacity_p50": round(cap_p50, 1),
            "empirical_capacity_p75": round(cap_p75, 1),
            "empirical_capacity_mean": round(cap_mean, 1),
            "recommended_capacity_per_unit": float(recommended_cap),
            "osrm_total_pairs": int(osrm_stats[0]),
            "osrm_fallback_pairs": int(osrm_stats[1]),
            "osrm_fallback_pct": round(100.0 * osrm_stats[1] / max(osrm_stats[0], 1), 4),
            "default_radius_km": profile.default_radius_km,
            "default_radius_min": profile.default_radius_min,
        }
        gold_meta_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("Gold layer built successfully: %s", gold_mun_path)
        return metadata
    finally:
        con.close()
