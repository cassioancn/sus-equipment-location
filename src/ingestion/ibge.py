"""Ingestion of official IBGE municipal data: localities, Census 2022 population,
municipal geometries (GeoJSON), and municipal seat coordinates.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests

from src.config import DATA_RAW, DATA_SILVER, DEFAULT_UF, UF_CODES

logger = logging.getLogger(__name__)

IBGE_LOCALIDADES_URL = (
    "https://servicodados.ibge.gov.br/api/v1/localidades/estados/{uf_code}/municipios"
)
# Tabela 4714: Censo Demográfico 2022 - População Residente (Variável 93)
IBGE_POP_2022_URL = (
    "https://servicodados.ibge.gov.br/api/v3/agregados/4714/periodos/2022/"
    "variaveis/93?localidades=N6[N3[{uf_code}]]"
)
# Malha municipal simplificada (leve para mapas interativos)
IBGE_MALHA_URL = (
    "https://servicodados.ibge.gov.br/api/v3/malhas/estados/{uf_code}"
    "?formato=application/vnd.geo+json&qualidade=minima&intrarregiao=municipio"
)
# Base derivada oficialmente das Sedes Municipais do IBGE (lat/lon da sede urbana)
MUNICIPIOS_SEDES_CSV_URL = (
    "https://raw.githubusercontent.com/kelvins/municipios-brasileiros/main/csv/municipios.csv"
)


def _get_json(url: str, timeout: int = 60) -> Any:
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def _polygon_centroid(geometry: dict[str, Any]) -> tuple[float, float]:
    """Compute area-weighted centroid (lat, lon) of a GeoJSON Polygon/MultiPolygon."""
    gtype = geometry.get("type")
    coords = geometry.get("coordinates", [])

    def ring_centroid_area(ring: list[list[float]]) -> tuple[float, float, float]:
        pts = np.asarray(ring, dtype=float)
        if len(pts) < 3:
            return float(pts[:, 0].mean()), float(pts[:, 1].mean()), 0.0
        x, y = pts[:, 0], pts[:, 1]
        x_next = np.roll(x, -1)
        y_next = np.roll(y, -1)
        cross = x * y_next - x_next * y
        area = 0.5 * np.sum(cross)
        if abs(area) < 1e-12:
            return float(x.mean()), float(y.mean()), 0.0
        cx = np.sum((x + x_next) * cross) / (6.0 * area)
        cy = np.sum((y + y_next) * cross) / (6.0 * area)
        return float(cx), float(cy), abs(float(area))

    if gtype == "Polygon":
        cx, cy, _ = ring_centroid_area(coords[0])
        return cy, cx  # lat, lon
    if gtype == "MultiPolygon":
        total_area = 0.0
        wx, wy = 0.0, 0.0
        for poly in coords:
            cx, cy, area = ring_centroid_area(poly[0])
            wx += cx * area
            wy += cy * area
            total_area += area
        if total_area > 0:
            return wy / total_area, wx / total_area
        pts = np.asarray(coords[0][0], dtype=float)
        return float(pts[:, 1].mean()), float(pts[:, 0].mean())
    raise ValueError(f"Unsupported geometry type: {gtype}")


def fetch_ibge_municipalities(uf: str = DEFAULT_UF, force: bool = False) -> tuple[pd.DataFrame, Path]:
    """Fetch IBGE municipalities, Census 2022 population, GeoJSON mesh and seat coordinates.

    Saves:
      - `data/raw/ibge/malha_{UF}.geojson`
      - `data/silver/ibge_municipios_{UF}.parquet`
    """
    uf = uf.upper()
    if uf not in UF_CODES:
        raise ValueError(f"Unknown UF: {uf}")
    uf_code = UF_CODES[uf]

    raw_dir = DATA_RAW / "ibge"
    raw_dir.mkdir(parents=True, exist_ok=True)
    malha_path = raw_dir / f"malha_{uf}.geojson"
    silver_path = DATA_SILVER / f"ibge_municipios_{uf}.parquet"

    if silver_path.exists() and malha_path.exists() and not force:
        logger.info("Loading cached IBGE municipalities from %s", silver_path)
        return pd.read_parquet(silver_path), malha_path

    # 1. Localities metadata
    logger.info("Fetching IBGE localities for %s (code %s)...", uf, uf_code)
    loc_data = _get_json(IBGE_LOCALIDADES_URL.format(uf_code=uf_code))
    loc_rows = []
    for item in loc_data:
        cod7 = str(item["id"]).zfill(7)
        micro = item.get("microrregiao") or {}
        meso = micro.get("mesorregiao") or {}
        reg_imed = item.get("regiao-imediata") or {}
        reg_inter = reg_imed.get("regiao-intermediaria") or {}
        loc_rows.append(
            {
                "cod_ibge_7": cod7,
                "cod_ibge_6": cod7[:6],
                "uf": uf,
                "nome_municipio": item["nome"],
                "microrregiao": micro.get("nome", ""),
                "mesorregiao": meso.get("nome", ""),
                "regiao_imediata": reg_imed.get("nome", ""),
                "regiao_intermediaria": reg_inter.get("nome", ""),
            }
        )
    df_loc = pd.DataFrame(loc_rows)

    # 2. Census 2022 Population
    logger.info("Fetching IBGE Census 2022 population for %s...", uf)
    pop_json = _get_json(IBGE_POP_2022_URL.format(uf_code=uf_code))
    series = pop_json[0]["resultados"][0]["series"]
    pop_rows = []
    for entry in series:
        cod7 = str(entry["localidade"]["id"]).zfill(7)
        val_str = entry["serie"].get("2022", "0")
        pop_val = int(val_str) if str(val_str).isdigit() else 0
        pop_rows.append({"cod_ibge_7": cod7, "populacao": pop_val})
    df_pop = pd.DataFrame(pop_rows)

    # 3. GeoJSON mesh
    logger.info("Fetching IBGE municipal GeoJSON mesh for %s...", uf)
    malha_json = _get_json(IBGE_MALHA_URL.format(uf_code=uf_code), timeout=120)
    malha_path.write_text(json.dumps(malha_json, ensure_ascii=False), encoding="utf-8")

    # Compute polygon centroids as fallback / reference
    centroid_rows = []
    for feat in malha_json.get("features", []):
        cod7 = str(feat["properties"]["codarea"]).zfill(7)
        lat_c, lon_c = _polygon_centroid(feat["geometry"])
        centroid_rows.append(
            {"cod_ibge_7": cod7, "lat_centroid": lat_c, "lon_centroid": lon_c}
        )
    df_centroids = pd.DataFrame(centroid_rows)

    # 4. Official municipal seat coordinates (urban seat lat/lon)
    df_sedes = None
    try:
        logger.info("Fetching municipal seat coordinates...")
        resp = requests.get(MUNICIPIOS_SEDES_CSV_URL, timeout=30)
        resp.raise_for_status()
        sedes_raw = raw_dir / "municipios_sedes.csv"
        sedes_raw.write_bytes(resp.content)
        df_sedes = pd.read_csv(sedes_raw, dtype={"codigo_ibge": str})
        df_sedes["cod_ibge_7"] = df_sedes["codigo_ibge"].str.zfill(7)
        df_sedes = df_sedes[["cod_ibge_7", "latitude", "longitude"]].rename(
            columns={"latitude": "lat_sede", "longitude": "lon_sede"}
        )
    except Exception as exc:
        logger.warning("Could not fetch seat CSV (%s); falling back to polygon centroids.", exc)

    # Merge everything
    df = df_loc.merge(df_pop, on="cod_ibge_7", how="left").merge(
        df_centroids, on="cod_ibge_7", how="left"
    )
    if df_sedes is not None:
        df = df.merge(df_sedes, on="cod_ibge_7", how="left")
        df["lat"] = df["lat_sede"].fillna(df["lat_centroid"])
        df["lon"] = df["lon_sede"].fillna(df["lon_centroid"])
        df["coord_source"] = np.where(df["lat_sede"].notna(), "ibge_sede", "polygon_centroid")
    else:
        df["lat"] = df["lat_centroid"]
        df["lon"] = df["lon_centroid"]
        df["coord_source"] = "polygon_centroid"

    df["populacao"] = df["populacao"].fillna(0).astype("int64")
    df = df.sort_values("cod_ibge_7").reset_index(drop=True)

    df.to_parquet(silver_path, index=False)
    logger.info(
        "Saved %d IBGE municipalities for %s (total pop: %s) to %s",
        len(df),
        uf,
        f"{df['populacao'].sum():,}",
        silver_path,
    )
    return df, malha_path
