"""Open-Meteo model registry and model-aware hourly request construction."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import time

import requests

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# These variables have been verified for the supported deterministic models.
# Optional variables are only requested from models with a known capability.
BASE_HOURLY_VARIABLES = [
    "cloud_cover",
    "cloud_cover_low",
    "cloud_cover_mid",
    "cloud_cover_high",
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "apparent_temperature",
    "precipitation",
    "precipitation_probability",
    "rain",
    "showers",
    "snowfall",
    "snow_depth",
    "weather_code",
    "surface_pressure",
    "pressure_msl",
    "cape",
    "shortwave_radiation",
    "direct_radiation",
    "direct_normal_irradiance",
    "diffuse_radiation",
    "shortwave_radiation_instant",
    "direct_radiation_instant",
    "direct_normal_irradiance_instant",
    "diffuse_radiation_instant",
    "sunshine_duration",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "wind_speed_80m",
    "wind_speed_100m",
    "wind_direction_100m",
]

PRESSURE_LEVELS = (700, 600, 500, 400, 300)
PRESSURE_VARIABLES = ("cloud_cover", "relative_humidity", "temperature", "geopotential_height", "wind_speed", "wind_direction")


def _pressure_fields() -> list[str]:
    return [f"{field}_{level}hPa" for level in PRESSURE_LEVELS for field in PRESSURE_VARIABLES]


MODEL_REGISTRY = {
    "ecmwf_ifs": {
        "name": "ECMWF IFS HRES",
        "provider": "ECMWF",
        "resolutionKm": 9,
        "priority": "P0",
        "enabled": True,
        "pressureLevels": "unsupported",
        "visibility": "supported",
        "hourlyVariables": [*BASE_HOURLY_VARIABLES, "visibility"],
    },
    "ecmwf_ifs025": {
        "name": "ECMWF IFS 0.25°",
        "provider": "ECMWF",
        "resolutionKm": 25,
        "priority": "P0",
        "enabled": True,
        "pressureLevels": "supported",
        "visibility": "unsupported",
        "hourlyVariables": [*BASE_HOURLY_VARIABLES, *_pressure_fields()],
    },
    "gfs_global": {
        "name": "NOAA GFS Global",
        "provider": "NOAA",
        "resolutionKm": 13,
        "priority": "P0",
        "enabled": True,
        # Pressure-level availability differs between Open-Meteo GFS products.
        "pressureLevels": "unverified",
        "visibility": "supported",
        "hourlyVariables": [*BASE_HOURLY_VARIABLES, "visibility"],
    },
    "icon_global": {
        "name": "DWD ICON Global",
        "provider": "DWD",
        "resolutionKm": 13,
        "priority": "P1",
        "enabled": True,
        "pressureLevels": "unverified",
        "visibility": "unsupported",
        "hourlyVariables": list(BASE_HOURLY_VARIABLES),
    },
    "ecmwf_aifs025": {
        "name": "ECMWF AIFS 0.25°",
        "provider": "ECMWF",
        "resolutionKm": 25,
        "priority": "P2",
        "enabled": False,
        "pressureLevels": "unverified",
        "visibility": "unverified",
        "hourlyVariables": list(BASE_HOURLY_VARIABLES),
    },
    "ecmwf_ifs025_ensemble": {
        "name": "ECMWF IFS Ensemble",
        "provider": "ECMWF",
        "resolutionKm": 25,
        "priority": "P2",
        "enabled": False,
        "pressureLevels": "unverified",
        "visibility": "unverified",
        "hourlyVariables": list(BASE_HOURLY_VARIABLES),
    },
}


class ModelError(ValueError):
    """Raised when a model is unknown or unavailable for deterministic fetches."""


class ModelFetchError(RuntimeError):
    """Raised when an Open-Meteo model request fails or returns invalid data."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _retry_after_delay(response, maximum_seconds: float) -> float | None:
    retry_after = getattr(response, "headers", {}).get("Retry-After")
    if retry_after is None:
        delay = 0.25
    else:
        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            try:
                retry_at = parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                delay = (retry_at - datetime.now(timezone.utc)).total_seconds()
            except (TypeError, ValueError, OverflowError):
                delay = 0.25
    delay = max(0.0, delay)
    return delay if delay <= maximum_seconds else None


def list_models(*, enabled_only: bool = False) -> list[dict]:
    models = []
    for model_id, details in MODEL_REGISTRY.items():
        if enabled_only and not details["enabled"]:
            continue
        models.append({"id": model_id, **deepcopy(details)})
    return models


def build_model_params(
    mountain: dict,
    model_id: str,
    *,
    forecast_days: int = 7,
    include_pressure_levels: bool = True,
) -> dict:
    if model_id not in MODEL_REGISTRY:
        raise ModelError(f"Unknown model: {model_id}")
    model = MODEL_REGISTRY[model_id]
    if not model["enabled"]:
        raise ModelError(f"Model is registered but not enabled: {model_id}")
    if not isinstance(forecast_days, int) or not 1 <= forecast_days <= 10:
        raise ModelError("forecast_days must be an integer from 1 to 10")

    variables = list(model["hourlyVariables"])
    if not include_pressure_levels or model["pressureLevels"] == "unsupported":
        variables = [field for field in variables if not any(field.endswith(f"_{level}hPa") for level in PRESSURE_LEVELS)]

    return {
        "latitude": mountain["latitude"],
        "longitude": mountain["longitude"],
        "hourly": ",".join(variables),
        "models": model_id,
        "forecast_days": forecast_days,
        "timezone": mountain.get("timezone", "UTC"),
    }


def missing_field_reasons(model_id: str) -> dict[str, str]:
    """Describe requested schema fields that the selected model cannot supply."""
    if model_id not in MODEL_REGISTRY:
        raise ModelError(f"Unknown model: {model_id}")
    model = MODEL_REGISTRY[model_id]
    supported = set(model["hourlyVariables"])
    missing = {field: "unsupported_by_model" for field in BASE_HOURLY_VARIABLES if field not in supported}
    if model["pressureLevels"] == "unsupported":
        missing.update({field: "model_has_no_pressure_level_output" for field in _pressure_fields()})
    elif model["pressureLevels"] == "unverified":
        missing.update({field: "capability_not_verified" for field in _pressure_fields()})
    if model["visibility"] == "unsupported":
        missing["visibility"] = "unsupported_by_model"
    elif model["visibility"] == "unverified":
        missing["visibility"] = "capability_not_verified"
    return missing


def fetch_model_forecast(
    mountain: dict,
    model_id: str,
    *,
    elevation_m: int | None = None,
    forecast_days: int = 7,
    include_pressure_levels: bool = True,
    session: requests.Session | None = None,
    timeout: float = 6,
    retry_429_attempts: int = 0,
    max_retry_after_seconds: float = 0.5,
) -> dict:
    """Fetch one model at one point and attach provenance and capability metadata."""
    model = MODEL_REGISTRY.get(model_id)
    params = build_model_params(
        mountain,
        model_id,
        forecast_days=forecast_days,
        include_pressure_levels=include_pressure_levels,
    )
    if elevation_m is not None:
        params["elevation"] = elevation_m

    http = session or requests.Session()
    payload = None
    for attempt in range(max(0, retry_429_attempts) + 1):
        try:
            response = http.get(OPEN_METEO_FORECAST_URL, params=params, timeout=timeout)
        except requests.RequestException as exc:
            raise ModelFetchError(f"Open-Meteo {model_id} request failed: {exc}") from exc

        if response.status_code == 429 and attempt < retry_429_attempts:
            delay = _retry_after_delay(response, max_retry_after_seconds)
            if delay is not None:
                time.sleep(delay)
                continue

        try:
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            status_code = response.status_code if isinstance(exc, requests.HTTPError) else None
            raise ModelFetchError(
                f"Open-Meteo {model_id} request failed: {exc}",
                status_code=status_code,
            ) from exc
        break

    if not isinstance(payload, dict) or payload.get("error"):
        reason = payload.get("reason", "invalid response") if isinstance(payload, dict) else "invalid response"
        raise ModelFetchError(f"Open-Meteo {model_id} error: {reason}")
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list):
        raise ModelFetchError(f"Open-Meteo {model_id} response has no hourly time series")

    times = hourly["time"]
    missing = missing_field_reasons(model_id)
    if not include_pressure_levels and model["pressureLevels"] == "supported":
        for field in _pressure_fields():
            missing[field] = "not_requested"
    returned_variables = set(hourly) - {"time"}
    for field in model["hourlyVariables"]:
        if field in params["hourly"].split(",") and field not in returned_variables:
            missing[field] = "upstream_omitted_field"

    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    warnings = []
    if model["pressureLevels"] == "unverified":
        warnings.append("pressure-level capabilities for this model require live verification")
    if model["visibility"] == "unverified":
        warnings.append("visibility capability for this model requires live verification")
    return {
        "status": "ok",
        "source": "Open-Meteo",
        "source_url": OPEN_METEO_FORECAST_URL,
        "model": model_id,
        "model_name": model["name"],
        "model_resolution_km": model["resolutionKm"],
        "model_run_time": None,
        "model_run_time_reason": "upstream response does not expose a verified model initialization time",
        "fetched_at": fetched_at,
        "cache_status": None,
        "valid_time": times,
        "forecast_start": times[0] if times else None,
        "forecast_end": times[-1] if times else None,
        "requested_latitude": mountain["latitude"],
        "requested_longitude": mountain["longitude"],
        "grid_latitude": payload.get("latitude"),
        "grid_longitude": payload.get("longitude"),
        "requested_elevation_m": elevation_m,
        "returned_elevation_m": payload.get("elevation"),
        "timezone": payload.get("timezone", mountain.get("timezone")),
        "units": payload.get("hourly_units", {}),
        "missing_fields": missing,
        "warnings": warnings,
        "errors": [],
        "hourly": hourly,
    }
