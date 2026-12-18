from __future__ import annotations

from datetime import datetime, timezone

import requests

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

HOURLY_VARIABLES = [
    "temperature_2m",
    "apparent_temperature",
    "dew_point_2m",
    "relative_humidity_2m",
    "precipitation_probability",
    "precipitation",
    "rain",
    "showers",
    "snowfall",
    "snow_depth",
    "cloud_cover",
    "cloud_cover_low",
    "cloud_cover_mid",
    "cloud_cover_high",
    "direct_radiation",
    "diffuse_radiation",
    "direct_normal_irradiance",
    "sunshine_duration",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "wind_speed_80m",
    "surface_pressure",
    "pressure_msl",
    "weather_code",
    "cape",
]


class FetchError(RuntimeError):
    pass


def build_params(mountain: dict) -> dict:
    elevations = mountain["ecmwf"]["elevations"]
    count = len(elevations)
    return {
        "latitude": ",".join([str(mountain["latitude"])] * count),
        "longitude": ",".join([str(mountain["longitude"])] * count),
        "elevation": ",".join(str(e) for e in elevations),
        "hourly": ",".join(HOURLY_VARIABLES),
        "models": mountain["ecmwf"]["model"],
        "forecast_days": 10,
        "timezone": mountain["timezone"],
    }


def fetch_ecmwf(mountain: dict, session: requests.Session | None = None, timeout: int = 60) -> dict:
    http = session or requests.Session()
    try:
        response = http.get(OPEN_METEO_URL, params=build_params(mountain), timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise FetchError(f"Open-Meteo request failed: {exc}") from exc

    if isinstance(payload, dict) and payload.get("error"):
        raise FetchError(f"Open-Meteo error: {payload.get('reason')}")
    if isinstance(payload, dict):
        payload = [payload]

    by_elevation = {int(round(item["elevation"])): item for item in payload}
    expected = mountain["ecmwf"]["elevations"]
    missing = [e for e in expected if e not in by_elevation]
    if missing:
        raise FetchError(f"Open-Meteo missing elevations: {missing}")

    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "fetchedAt": fetched_at,
        "model": mountain["ecmwf"]["model"],
        "raw": payload,
        "byElevation": {str(e): by_elevation[e] for e in expected},
    }
