"""Ingestion of official DATASUS microdata via PySUS 2.x (Cloud/DuckLake Parquet mirror):
- CNES EQ (Equipamentos) -> latest available competence
- CNES ST (Estabelecimentos) -> matching competence
- SIA PA (Produção Ambulatorial) -> latest 12 months, filtered & aggregated in DuckDB
  by (competencia, proc_prefix, pa_proc_id, origem_ibge_6, destino_ibge_6, cnes).

Saves standardized Parquet tables into `data/silver/`.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Iterable

import duckdb
import pandas as pd
import pysus

from src.config import DATA_RAW, DATA_SILVER, DEFAULT_UF

logger = logging.getLogger(__name__)

# Prefixes to retain from SIA-PA (Tomografia=0206, Ressonância=0207, Hemodiálise=030501)
DEFAULT_SIA_PREFIXES = ("0206", "0207", "030501")

_PYSUS_CACHE = DATA_RAW / "pysus_cache"
_PYSUS_CACHE.mkdir(parents=True, exist_ok=True)
pysus.set_cache(str(_PYSUS_CACHE))


def _extract_year_month(file_name: str, prefix: str, uf: str) -> tuple[int, int] | None:
    """Extract (year, month) from a DATASUS filename like `EQRS2610.parquet` or `PARS2510a.parquet`."""
    base = Path(str(file_name)).name
    m = re.match(
        rf"^{re.escape(prefix)}{re.escape(uf.upper())}(\d{{2}})(\d{{2}})[a-z]?\.",
        base,
        re.IGNORECASE,
    )
    if not m:
        return None
    yy = int(m.group(1))
    mm = int(m.group(2))
    year = 1900 + yy if yy >= 90 else 2000 + yy
    return year, mm


def _discover_available_periods(
    dataset: str, group: str, uf: str, years: list[int] | None = None
) -> list[tuple[int, int]]:
    """List sorted unique (year, month) periods available in PySUS for dataset/group/uf."""
    if years is None:
        years = [2024, 2025, 2026]
    listing = pysus.ftp.list_files(dataset, state=uf.upper(), group=group, year=years)
    names = listing["name"].tolist() if isinstance(listing, pd.DataFrame) and "name" in listing.columns else list(listing)
    periods: set[tuple[int, int]] = set()
    for name in names:
        ym = _extract_year_month(str(name), group, uf)
        if ym is not None:
            periods.add(ym)
    return sorted(periods)


def ingest_cnes_eq(
    uf: str = DEFAULT_UF,
    year: int | None = None,
    month: int | None = None,
    force: bool = False,
) -> tuple[pd.DataFrame, str]:
    """Download and standardize CNES EQ (Equipamentos) for a UF.

    Returns (df, competence_YYYYMM).
    """
    uf = uf.upper()
    silver_path = DATA_SILVER / f"cnes_eq_{uf}.parquet"
    meta_path = DATA_SILVER / f"cnes_eq_{uf}.meta.txt"

    if silver_path.exists() and meta_path.exists() and not force:
        comp = meta_path.read_text(encoding="utf-8").strip()
        logger.info("Loading cached CNES EQ (%s) from %s", comp, silver_path)
        return pd.read_parquet(silver_path), comp

    if year is None or month is None:
        periods = _discover_available_periods("cnes", "EQ", uf)
        if not periods:
            raise RuntimeError(f"No CNES EQ periods found for UF={uf}")
        year, month = periods[-1]

    comp_yyyymm = f"{year}{month:02d}"
    logger.info("Downloading CNES EQ %s (%s) via PySUS...", uf, comp_yyyymm)
    files = pysus.ftp.cnes(state=uf, year=year, month=month, group="EQ")
    if isinstance(files, (str, Path)):
        files = [str(files)]

    con = duckdb.connect()
    try:
        file_list_sql = ", ".join(f"'{Path(f).as_posix()}'" for f in files)
        out = con.execute(
            f"""
            SELECT
                LPAD(TRIM(CAST(CNES AS VARCHAR)), 7, '0') AS cnes,
                SUBSTR(TRIM(CAST(CODUFMUN AS VARCHAR)), 1, 6) AS cod_ibge_6,
                LPAD(TRIM(CAST(TIPEQUIP AS VARCHAR)), 2, '0') AS tipequip,
                LPAD(TRIM(CAST(CODEQUIP AS VARCHAR)), 2, '0') AS codequip,
                COALESCE(TRY_CAST(QT_EXIST AS INTEGER), 0) AS qt_exist,
                COALESCE(TRY_CAST(QT_USO AS INTEGER), 0) AS qt_uso,
                COALESCE(TRY_CAST(IND_SUS AS TINYINT), 0) AS ind_sus,
                COALESCE(TRY_CAST(IND_NSUS AS TINYINT), 0) AS ind_nsus,
                '{comp_yyyymm}' AS competencia
            FROM read_parquet([{file_list_sql}])
            """
        ).df()
    finally:
        con.close()

    out.to_parquet(silver_path, index=False)
    meta_path.write_text(comp_yyyymm, encoding="utf-8")
    logger.info("Saved CNES EQ %s (%s): %d rows -> %s", uf, comp_yyyymm, len(out), silver_path)
    return out, comp_yyyymm


def ingest_cnes_st(
    uf: str = DEFAULT_UF,
    competence: str | None = None,
    force: bool = False,
) -> tuple[pd.DataFrame, str]:
    """Download and standardize CNES ST (Estabelecimentos) for a UF."""
    uf = uf.upper()
    silver_path = DATA_SILVER / f"cnes_st_{uf}.parquet"
    meta_path = DATA_SILVER / f"cnes_st_{uf}.meta.txt"

    if silver_path.exists() and meta_path.exists() and not force:
        comp = meta_path.read_text(encoding="utf-8").strip()
        logger.info("Loading cached CNES ST (%s) from %s", comp, silver_path)
        return pd.read_parquet(silver_path), comp

    if competence and len(competence) == 6:
        year, month = int(competence[:4]), int(competence[4:])
    else:
        periods = _discover_available_periods("cnes", "ST", uf)
        if not periods:
            raise RuntimeError(f"No CNES ST periods found for UF={uf}")
        year, month = periods[-1]

    comp_yyyymm = f"{year}{month:02d}"
    logger.info("Downloading CNES ST %s (%s) via PySUS...", uf, comp_yyyymm)
    files = pysus.ftp.cnes(state=uf, year=year, month=month, group="ST")
    if isinstance(files, (str, Path)):
        files = [str(files)]

    con = duckdb.connect()
    try:
        file_list_sql = ", ".join(f"'{Path(f).as_posix()}'" for f in files)
        # Inspect columns to handle minor schema differences cleanly
        cols = set(
            con.execute(f"DESCRIBE SELECT * FROM read_parquet([{file_list_sql}])").df()["column_name"].tolist()
        )
        gestao_col = "TPGESTAO" if "TPGESTAO" in cols else ("TP_GESTAO" if "TP_GESTAO" in cols else "''")
        leito_expr_parts = [
            f"COALESCE(TRY_CAST({c} AS INTEGER), 0)"
            for c in ("QTLEITP1", "QTLEITP2", "QTLEITP3")
            if c in cols
        ]
        leito_expr = " + ".join(leito_expr_parts) if leito_expr_parts else "0"

        out = con.execute(
            f"""
            SELECT
                LPAD(TRIM(CAST(CNES AS VARCHAR)), 7, '0') AS cnes,
                SUBSTR(TRIM(CAST(CODUFMUN AS VARCHAR)), 1, 6) AS cod_ibge_6,
                LPAD(TRIM(CAST(TP_UNID AS VARCHAR)), 2, '0') AS tp_unid,
                TRIM(CAST({gestao_col} AS VARCHAR)) AS tp_gestao,
                COALESCE(TRY_CAST(VINC_SUS AS TINYINT), 0) AS vinc_sus,
                ({leito_expr})::INTEGER AS leitos_sus_aprox,
                '{comp_yyyymm}' AS competencia
            FROM read_parquet([{file_list_sql}])
            """
        ).df()
    finally:
        con.close()

    out.to_parquet(silver_path, index=False)
    meta_path.write_text(comp_yyyymm, encoding="utf-8")
    logger.info("Saved CNES ST %s (%s): %d rows -> %s", uf, comp_yyyymm, len(out), silver_path)
    return out, comp_yyyymm


def ingest_sia_pa(
    uf: str = DEFAULT_UF,
    n_months: int = 12,
    proc_prefixes: Iterable[str] = DEFAULT_SIA_PREFIXES,
    force: bool = False,
) -> tuple[pd.DataFrame, list[str]]:
    """Download the latest `n_months` of SIA-PA for a UF via PySUS and aggregate in DuckDB.

    Retains all high-complexity outpatient procedures matching `proc_prefixes`
    grouped by (competencia, proc_prefix, pa_proc_id, origem_ibge_6, destino_ibge_6, cnes).
    """
    uf = uf.upper()
    silver_path = DATA_SILVER / f"sia_pa_od_{uf}.parquet"
    meta_path = DATA_SILVER / f"sia_pa_od_{uf}.meta.txt"

    if silver_path.exists() and meta_path.exists() and not force:
        comps = meta_path.read_text(encoding="utf-8").strip().splitlines()
        logger.info("Loading cached SIA-PA (%d months) from %s", len(comps), silver_path)
        return pd.read_parquet(silver_path), comps

    periods = _discover_available_periods("sia", "PA", uf, years=[2024, 2025, 2026])
    if not periods:
        raise RuntimeError(f"No SIA-PA periods found for UF={uf}")

    selected_periods = periods[-n_months:]
    comp_strs = [f"{y}{m:02d}" for y, m in selected_periods]
    logger.info(
        "Downloading %d months of SIA-PA for %s: %s .. %s",
        len(selected_periods),
        uf,
        comp_strs[0],
        comp_strs[-1],
    )

    prefixes = tuple(proc_prefixes)
    like_clauses = " OR ".join(f"TRIM(CAST(PA_PROC_ID AS VARCHAR)) LIKE '{p}%'" for p in prefixes)
    case_clauses = " ".join(
        f"WHEN TRIM(CAST(PA_PROC_ID AS VARCHAR)) LIKE '{p}%' THEN '{p}'" for p in prefixes
    )

    con = duckdb.connect()
    dfs: list[pd.DataFrame] = []
    try:
        for year, month in selected_periods:
            comp = f"{year}{month:02d}"
            logger.info("  Fetching SIA-PA %s %s...", uf, comp)
            files = pysus.ftp.sia(state=uf, year=year, month=month, group="PA")
            if isinstance(files, (str, Path)):
                files = [str(files)]
            if not files:
                logger.warning("  No files returned for SIA-PA %s %s", uf, comp)
                continue

            file_list_sql = ", ".join(f"'{Path(f).as_posix()}'" for f in files)
            df_m = con.execute(
                f"""
                SELECT
                    '{comp}' AS competencia,
                    CASE {case_clauses} ELSE 'OTHER' END AS proc_prefix,
                    TRIM(CAST(PA_PROC_ID AS VARCHAR)) AS pa_proc_id,
                    SUBSTR(TRIM(CAST(PA_MUNPCN AS VARCHAR)), 1, 6) AS origem_ibge_6,
                    SUBSTR(TRIM(CAST(PA_UFMUN AS VARCHAR)), 1, 6) AS destino_ibge_6,
                    LPAD(TRIM(CAST(PA_CODUNI AS VARCHAR)), 7, '0') AS cnes,
                    SUM(COALESCE(TRY_CAST(PA_QTDPRO AS BIGINT), 0))::BIGINT AS qtd_produzida,
                    SUM(COALESCE(TRY_CAST(PA_QTDAPR AS BIGINT), 0))::BIGINT AS qtd_aprovada,
                    SUM(COALESCE(TRY_CAST(PA_VALAPR AS DOUBLE), 0.0))::DOUBLE AS val_aprovado
                FROM read_parquet([{file_list_sql}])
                WHERE {like_clauses}
                GROUP BY 1, 2, 3, 4, 5, 6
                """
            ).df()
            logger.info(
                "  Aggregated SIA-PA %s %s -> %d rows (%s approved exams)",
                uf,
                comp,
                len(df_m),
                f"{int(df_m['qtd_aprovada'].sum()):,}" if len(df_m) else "0",
            )
            dfs.append(df_m)
    finally:
        con.close()

    df_all = pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()
    df_all.to_parquet(silver_path, index=False)
    meta_path.write_text("\n".join(comp_strs), encoding="utf-8")
    logger.info(
        "Saved SIA-PA O-D %s (%d months, %d rows) -> %s",
        uf,
        len(comp_strs),
        len(df_all),
        silver_path,
    )
    return df_all, comp_strs
