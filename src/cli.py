"""Command-line interface to run the end-to-end SUS Optimal Equipment Location pipeline."""

from __future__ import annotations

import argparse
import logging

from src.config import DEFAULT_EQUIPMENT, DEFAULT_UF, EQUIPMENT_PROFILES


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="SUS Optimal Equipment Location (Operations Research) Pipeline CLI"
    )
    parser.add_argument(
        "command",
        choices=["ingest", "osrm", "transform", "all"],
        help="Pipeline stage to execute",
    )
    parser.add_argument("--uf", default=DEFAULT_UF, help="State UF code (default: RS)")
    parser.add_argument(
        "--equipment",
        default=DEFAULT_EQUIPMENT,
        choices=list(EQUIPMENT_PROFILES.keys()),
        help="Equipment profile key (default: tomografo)",
    )
    parser.add_argument("--months", type=int, default=12, help="Number of SIA-PA months (default: 12)")
    parser.add_argument("--force", action="store_true", help="Force re-download / recompute")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose logging")
    args = parser.parse_args()

    setup_logging(args.verbose)
    uf = args.uf.upper()

    if args.command in ("ingest", "all"):
        from src.ingestion.datasus import ingest_cnes_eq, ingest_cnes_st, ingest_sia_pa
        from src.ingestion.ibge import fetch_ibge_municipalities

        fetch_ibge_municipalities(uf=uf, force=args.force)
        _, comp = ingest_cnes_eq(uf=uf, force=args.force)
        ingest_cnes_st(uf=uf, competence=comp, force=args.force)
        ingest_sia_pa(uf=uf, n_months=args.months, force=args.force)

    if args.command in ("osrm", "all"):
        import pandas as pd
        from src.config import DATA_SILVER
        from src.ingestion.osrm import build_osrm_matrix

        df_mun = pd.read_parquet(DATA_SILVER / f"ibge_municipios_{uf}.parquet")
        build_osrm_matrix(df_mun=df_mun, uf=uf, force=args.force)

    if args.command in ("transform", "all"):
        from src.transform.build_gold import build_gold_layer

        build_gold_layer(uf=uf, equipment_key=args.equipment)


if __name__ == "__main__":
    main()
