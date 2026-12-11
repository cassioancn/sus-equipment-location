"""Build real road distance (km) and travel time (min) N x N matrices using OSRM Table API.

Uses batched requests (respecting public OSRM's ~100 coordinate URL limit),
per-block checkpointing for resumability, exponential backoff on transient errors,
and a transparent geodesic (Haversine * circuity) fallback for unreachable pairs.
"""

from __future__ import annotations

import logging
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from src.config import (
    AVG_FALLBACK_SPEED_KMH,
    CIRCUITY_FACTOR_FALLBACK,
    DATA_RAW,
    DATA_SILVER,
    DEFAULT_UF,
    OSRM_BASE_URL,
)

logger = logging.getLogger(__name__)

# Keep total coordinates per request (src_block + dst_block) <= 90 for public OSRM
DEFAULT_BLOCK_SIZE = 45


def haversine_km_matrix(
    lats_src: np.ndarray,
    lons_src: np.ndarray,
    lats_dst: np.ndarray,
    lons_dst: np.ndarray,
) -> np.ndarray:
    """Vectorized Haversine distance in km between two sets of coordinates."""
    r = 6371.0088
    lat1 = np.radians(lats_src)[:, None]
    lon1 = np.radians(lons_src)[:, None]
    lat2 = np.radians(lats_dst)[None, :]
    lon2 = np.radians(lons_dst)[None, :]
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2.0) ** 2
    return 2.0 * r * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def _query_osrm_block(
    session: requests.Session,
    src_coords: list[tuple[float, float]],
    dst_coords: list[tuple[float, float]],
    same_block: bool,
    base_url: str = OSRM_BASE_URL,
    max_retries: int = 5,
) -> tuple[np.ndarray, np.ndarray]:
    """Query OSRM /table/v1/driving for a (src_block x dst_block) pair.

    Args:
        src_coords: list of (lon, lat) tuples for sources.
        dst_coords: list of (lon, lat) tuples for destinations.
        same_block: if True, sources == destinations (send only once).

    Returns:
        (distances_m, durations_s) arrays of shape (len(src), len(dst)) with NaN for nulls.
    """
    if same_block:
        all_coords = src_coords
        src_idx = list(range(len(src_coords)))
        dst_idx = list(range(len(src_coords)))
    else:
        all_coords = src_coords + dst_coords
        src_idx = list(range(len(src_coords)))
        dst_idx = list(range(len(src_coords), len(src_coords) + len(dst_coords)))

    coord_str = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in all_coords)
    url = f"{base_url.rstrip('/')}/table/v1/driving/{coord_str}"
    params = {
        "sources": ";".join(map(str, src_idx)),
        "destinations": ";".join(map(str, dst_idx)),
        "annotations": "distance,duration",
    }

    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = session.get(url, params=params, timeout=60)
            if resp.status_code in (429, 500, 502, 503, 504):
                wait = min(2.0 ** attempt, 30.0)
                logger.warning(
                    "OSRM HTTP %s (attempt %d/%d). Sleeping %.1fs...",
                    resp.status_code,
                    attempt,
                    max_retries,
                    wait,
                )
                time.sleep(wait)
                continue
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("code") != "Ok":
                raise RuntimeError(f"OSRM returned code={payload.get('code')}: {payload.get('message')}")
            dist = np.array(
                [[np.nan if v is None else float(v) for v in row] for row in payload["distances"]],
                dtype=np.float64,
            )
            dur = np.array(
                [[np.nan if v is None else float(v) for v in row] for row in payload["durations"]],
                dtype=np.float64,
            )
            return dist, dur
        except Exception as exc:
            last_err = exc
            wait = min(2.0 ** attempt, 30.0)
            logger.warning(
                "OSRM request error (%s) attempt %d/%d. Retrying in %.1fs...",
                exc,
                attempt,
                max_retries,
                wait,
            )
            time.sleep(wait)

    raise RuntimeError(f"OSRM block failed after {max_retries} attempts: {last_err}")


def build_osrm_matrix(
    df_mun: pd.DataFrame,
    uf: str = DEFAULT_UF,
    block_size: int = DEFAULT_BLOCK_SIZE,
    base_url: str = OSRM_BASE_URL,
    delay_seconds: float = 0.25,
    force: bool = False,
) -> Path:
    """Build or load the N x N road distance/duration matrix for a state's municipalities.

    Saves to `data/silver/osrm_matrix_{UF}.parquet` with columns:
      origem_ibge_6, destino_ibge_6, distancia_km, tempo_min, is_fallback
    """
    uf = uf.upper()
    out_path = DATA_SILVER / f"osrm_matrix_{uf}.parquet"
    if out_path.exists() and not force:
        logger.info("Using cached OSRM matrix at %s", out_path)
        return out_path

    cache_dir = DATA_RAW / "osrm_blocks" / uf
    cache_dir.mkdir(parents=True, exist_ok=True)

    df = df_mun.sort_values("cod_ibge_6").reset_index(drop=True)
    n = len(df)
    codes = df["cod_ibge_6"].astype(str).tolist()
    lats = df["lat"].to_numpy(dtype=np.float64)
    lons = df["lon"].to_numpy(dtype=np.float64)

    n_blocks = math.ceil(n / block_size)
    total_calls = n_blocks * n_blocks
    logger.info(
        "Building OSRM matrix for %s (%d municipalities, %d blocks -> %d requests)...",
        uf,
        n,
        n_blocks,
        total_calls,
    )

    dist_km = np.full((n, n), np.nan, dtype=np.float64)
    dur_min = np.full((n, n), np.nan, dtype=np.float64)

    session = requests.Session()
    session.headers.update({"User-Agent": "sus-equipment-location-portfolio/0.1"})

    completed = 0
    for bi in range(n_blocks):
        i0, i1 = bi * block_size, min((bi + 1) * block_size, n)
        src_coords = list(zip(lons[i0:i1], lats[i0:i1]))
        for bj in range(n_blocks):
            j0, j1 = bj * block_size, min((bj + 1) * block_size, n)
            block_file = cache_dir / f"block_{bi}_{bj}.npz"

            if block_file.exists() and not force:
                cached = np.load(block_file)
                d_m, t_s = cached["dist_m"], cached["dur_s"]
            else:
                dst_coords = list(zip(lons[j0:j1], lats[j0:j1]))
                d_m, t_s = _query_osrm_block(
                    session=session,
                    src_coords=src_coords,
                    dst_coords=dst_coords,
                    same_block=(bi == bj),
                    base_url=base_url,
                )
                np.savez_compressed(block_file, dist_m=d_m, dur_s=t_s)
                if delay_seconds > 0:
                    time.sleep(delay_seconds)

            dist_km[i0:i1, j0:j1] = d_m / 1000.0
            dur_min[i0:i1, j0:j1] = t_s / 60.0
            completed += 1
            if completed % 20 == 0 or completed == total_calls:
                logger.info("OSRM progress: %d / %d blocks (%.1f%%)", completed, total_calls, 100.0 * completed / total_calls)

    # Diagonal is always exact zero
    np.fill_diagonal(dist_km, 0.0)
    np.fill_diagonal(dur_min, 0.0)

    # Fallback for any unreachable pairs (NaN) using Haversine * circuity
    fallback_mask = np.isnan(dist_km) | np.isnan(dur_min)
    n_fallback = int(fallback_mask.sum())
    if n_fallback > 0:
        logger.warning(
            "%d pairs (%.3f%%) had no OSRM route; applying geodesic fallback (x%.2f).",
            n_fallback,
            100.0 * n_fallback / (n * n),
            CIRCUITY_FACTOR_FALLBACK,
        )
        hav_km = haversine_km_matrix(lats, lons, lats, lons) * CIRCUITY_FACTOR_FALLBACK
        hav_min = (hav_km / AVG_FALLBACK_SPEED_KMH) * 60.0
        dist_km = np.where(fallback_mask, hav_km, dist_km)
        dur_min = np.where(fallback_mask, hav_min, dur_min)

    # Flatten into compact Parquet table
    orig_col = np.repeat(codes, n)
    dest_col = np.tile(codes, n)
    out_df = pd.DataFrame(
        {
            "origem_ibge_6": orig_col,
            "destino_ibge_6": dest_col,
            "distancia_km": dist_km.ravel().astype(np.float32),
            "tempo_min": dur_min.ravel().astype(np.float32),
            "is_fallback": fallback_mask.ravel(),
        }
    )
    out_df.to_parquet(out_path, index=False)
    logger.info(
        "Saved OSRM matrix (%d rows, %.2f MB) to %s",
        len(out_df),
        out_path.stat().st_size / (1024 * 1024),
        out_path,
    )
    return out_path
