"""Route handlers shared by Vercel file handlers and the unified WSGI entrypoint."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import parse_qs

from mlf.config import load_config
from mlf.fetch_mountain_forecast import fetch_mountain_forecast
from mlf.http_responses import build_json_response
from mlf.live import LIVE_CACHE_SECONDS, build_live_payload
from mlf.models import MODEL_REGISTRY, ModelError, ModelFetchError, fetch_model_forecast

V2_CACHE_SECONDS = 600
MOUNTAIN_FORECAST_TIMEOUT_SECONDS = 8
MAX_MODELS_PER_REQUEST = 4
MAX_SAMPLE_MODEL_REQUESTS = 8
MAX_SAMPLE_CONCURRENCY = 4
SAMPLE_MODEL_TIMEOUT_SECONDS = 3
SAMPLE_429_RETRY_ATTEMPTS = 1
SAMPLE_MAX_RETRY_AFTER_SECONDS = 1.0
AI_HOURLY_FIELDS = {
    "cloud_cover",
    "cloud_cover_low",
    "cloud_cover_mid",
    "cloud_cover_high",
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "apparent_temperature",
    "precipitation_probability",
    "precipitation",
    "rain",
    "showers",
    "snowfall",
    "weather_code",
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
    "cloud_cover_700hPa",
    "cloud_cover_500hPa",
    "relative_humidity_700hPa",
    "relative_humidity_500hPa",
    "temperature_700hPa",
    "temperature_500hPa",
    "wind_speed_700hPa",
    "wind_speed_500hPa",
}


def _first(query: dict[str, list[str]], key: str, default: str = "") -> str:
    values = query.get(key)
    return values[0] if values else default


def live_response(query_string: str) -> tuple[int, dict[str, str], bytes]:
    query = parse_qs(query_string, keep_blank_values=True)
    config = load_config()
    available_mountains = [item["id"] for item in config["mountains"]]

    mountain_id = _first(query, "mountain").strip()
    if not mountain_id:
        return build_json_response(
            400,
            {
                "error": "missing_mountain",
                "message": "mountain is required",
                "availableMountains": available_mountains,
            },
        )

    try:
        elevation = int(_first(query, "elevation"))
    except ValueError:
        return build_json_response(
            400,
            {"error": "invalid_elevation", "message": "elevation must be an integer"},
        )

    mountain = next((item for item in config["mountains"] if item["id"] == mountain_id), None)
    if mountain is None:
        return build_json_response(
            404,
            {
                "error": "unknown_mountain",
                "mountain": mountain_id,
                "availableMountains": available_mountains,
            },
        )

    status, payload = build_live_payload(mountain, elevation)
    cache_seconds = LIVE_CACHE_SECONDS if status == 200 else 0
    return build_json_response(status, payload, cache_seconds=cache_seconds)


def v2_forecast_response(query_string: str) -> tuple[int, dict[str, str], bytes]:
    query = parse_qs(query_string, keep_blank_values=True)
    config = load_config()
    mountains = config["mountains"]
    mountain_id = _first(query, "mountain").strip()
    model_id = _first(query, "model").strip()
    if not mountain_id:
        return build_json_response(
            400,
            {"error": "missing_mountain", "availableMountains": [m["id"] for m in mountains]},
        )
    if not model_id:
        return build_json_response(
            400,
            {"error": "missing_model", "availableModels": list(MODEL_REGISTRY)},
        )

    mountain = next((item for item in mountains if item["id"] == mountain_id), None)
    if mountain is None:
        return build_json_response(404, {"error": "unknown_mountain", "mountain": mountain_id})
    if model_id not in MODEL_REGISTRY:
        return build_json_response(
            404,
            {
                "error": "unknown_model",
                "model": model_id,
                "availableModels": list(MODEL_REGISTRY),
            },
        )
    if not MODEL_REGISTRY[model_id]["enabled"]:
        return build_json_response(409, {"error": "model_not_enabled", "model": model_id})

    try:
        elevation_m = int(_first(query, "elevation", str(mountain["summitElevationM"])))
    except ValueError:
        return build_json_response(
            400,
            {"error": "invalid_elevation", "message": "elevation must be an integer"},
        )
    try:
        forecast_days = int(_first(query, "forecast_days", "7"))
    except ValueError:
        return build_json_response(
            400,
            {
                "error": "invalid_forecast_days",
                "message": "forecast_days must be an integer from 1 to 10",
            },
        )
    include_pressure = _first(query, "pressure_levels", "true").lower() not in {"0", "false", "no"}

    try:
        source = fetch_model_forecast(
            mountain,
            model_id,
            elevation_m=elevation_m,
            forecast_days=forecast_days,
            include_pressure_levels=include_pressure,
        )
    except ModelError as exc:
        return build_json_response(400, {"error": "invalid_request", "message": str(exc)})
    except ModelFetchError as exc:
        return build_json_response(
            502,
            {"error": "upstream_unavailable", "model": model_id, "message": str(exc)},
        )

    return build_json_response(
        200,
        {
            "schema_version": "2.0",
            "mountain": {
                "id": mountain["id"],
                "name": mountain["name"],
                "latitude": mountain["latitude"],
                "longitude": mountain["longitude"],
                "summit_elevation_m": mountain["summitElevationM"],
                "timezone": mountain.get("timezone", "UTC"),
            },
            "data": source,
        },
        cache_seconds=V2_CACHE_SECONDS,
    )


def v2_mountain_forecast_response(query_string: str) -> tuple[int, dict[str, str], bytes]:
    query = parse_qs(query_string, keep_blank_values=True)
    mountains = load_config()["mountains"]
    mountain_id = _first(query, "mountain").strip()
    if not mountain_id:
        return build_json_response(
            400,
            {"error": "missing_mountain", "available_mountains": [m["id"] for m in mountains]},
        )

    mountain = next((item for item in mountains if item["id"] == mountain_id), None)
    if mountain is None:
        return build_json_response(404, {"error": "unknown_mountain", "mountain": mountain_id})

    try:
        elevation_m = int(_first(query, "elevation", str(mountain["summitElevationM"])))
    except ValueError:
        return build_json_response(
            400, {"error": "invalid_elevation", "message": "elevation must be an integer"}
        )

    available_elevations = mountain.get("mountainForecast", {}).get("elevations", [])
    if elevation_m not in available_elevations:
        return build_json_response(
            400,
            {
                "error": "unsupported_elevation",
                "elevation_m": elevation_m,
                "available_elevations_m": available_elevations,
            },
        )

    source_mountain = {
        **mountain,
        "mountainForecast": {**mountain["mountainForecast"], "elevations": [elevation_m]},
    }
    try:
        fetched = fetch_mountain_forecast(
            source_mountain, timeout=MOUNTAIN_FORECAST_TIMEOUT_SECONDS
        )
        elevation_data = fetched["byElevation"][str(elevation_m)]
    except Exception as exc:  # noqa: BLE001 - isolate upstream failure at this source boundary
        return build_json_response(
            502,
            {
                "error": "upstream_unavailable",
                "source": "mountain_forecast",
                "mountain": mountain_id,
                "elevation_m": elevation_m,
                "message": str(exc),
            },
        )

    field_names = {
        "hourLocal": "hour_local",
        "cloudBaseM": "cloud_base_m",
        "windSpeedKmh": "wind_speed_kmh",
        "windDirection": "wind_direction",
        "snowCm": "snow_cm",
        "rainMm": "rain_mm",
        "tempMaxC": "temp_max_c",
        "tempMinC": "temp_min_c",
        "tempChillC": "temp_chill_c",
        "freezingLevelM": "freezing_level_m",
        "sunriseLocal": "sunrise_local",
        "sunsetLocal": "sunset_local",
    }
    units = {
        "cloud_base_m": "m",
        "wind_speed_kmh": "km/h",
        "snow_cm": "cm",
        "rain_mm": "mm",
        "temp_max_c": "°C",
        "temp_min_c": "°C",
        "temp_chill_c": "°C",
        "freezing_level_m": "m",
    }
    periods = [
        {field_names.get(key, key): value for key, value in period.items()}
        for period in elevation_data.get("periods", [])
    ]

    return build_json_response(
        200,
        {
            "schema_version": "2.0",
            "mode": "live",
            "status": "ok",
            "generated_at": datetime.now(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z"),
            "mountain": {
                "id": mountain["id"],
                "name": mountain["name"],
                "timezone": mountain.get("timezone", "UTC"),
            },
            "source": {
                "id": "mountain_forecast",
                "name": "Mountain-Forecast",
                "url": elevation_data.get("sourceUrl"),
                "fetched_at": fetched.get("fetchedAt"),
                "elevation_m": elevation_m,
            },
            "data": {"periods": periods, "units": units},
        },
        cache_seconds=V2_CACHE_SECONDS,
    )


def _ai_model_view(source: dict) -> dict:
    hourly = source.get("hourly", {})
    compact_hourly = {
        field: values
        for field, values in hourly.items()
        if field == "time" or field in AI_HOURLY_FIELDS
    }
    omitted_fields = sorted(field for field in hourly if field != "time" and field not in compact_hourly)
    return {
        key: value
        for key, value in source.items()
        if key not in {"hourly"}
    } | {
        "hourly": compact_hourly,
        "omitted_fields": omitted_fields,
    }


def _fetch_v2_model(
    mountain: dict,
    model_id: str,
    elevation_m: int,
    forecast_days: int,
    include_pressure: bool,
    *,
    timeout: float = 6,
    retry_429_attempts: int = 0,
    max_retry_after_seconds: float = 0.5,
) -> dict:
    try:
        return fetch_model_forecast(
            mountain,
            model_id,
            elevation_m=elevation_m,
            forecast_days=forecast_days,
            include_pressure_levels=include_pressure,
            timeout=timeout,
            retry_429_attempts=retry_429_attempts,
            max_retry_after_seconds=max_retry_after_seconds,
        )
    except Exception as exc:  # noqa: BLE001 - preserve successful models when one source fails
        return {
            "status": "error",
            "source": "Open-Meteo",
            "model": model_id,
            "model_name": MODEL_REGISTRY[model_id]["name"],
            "error": str(exc),
        }


def v2_live_response(query_string: str) -> tuple[int, dict[str, str], bytes]:
    query = parse_qs(query_string, keep_blank_values=True)
    config = load_config()
    mountains = config["mountains"]
    mountain_id = _first(query, "mountain").strip()
    if not mountain_id:
        return build_json_response(
            400,
            {"error": "missing_mountain", "availableMountains": [item["id"] for item in mountains]},
        )

    mountain = next((item for item in mountains if item["id"] == mountain_id), None)
    if mountain is None:
        return build_json_response(404, {"error": "unknown_mountain", "mountain": mountain_id})

    output_format = _first(query, "format", "full").strip().lower()
    if output_format not in {"full", "ai"}:
        return build_json_response(
            400,
            {"error": "invalid_format", "format": output_format, "availableFormats": ["full", "ai"]},
        )

    raw_models = _first(query, "models").strip()
    if raw_models:
        model_ids = list(dict.fromkeys(item.strip() for item in raw_models.split(",") if item.strip()))
    else:
        model_ids = [model_id for model_id, details in MODEL_REGISTRY.items() if details["enabled"]]
    if not model_ids:
        return build_json_response(400, {"error": "empty_models", "availableModels": list(MODEL_REGISTRY)})
    if len(model_ids) > MAX_MODELS_PER_REQUEST:
        return build_json_response(
            400,
            {"error": "too_many_models", "maximum": MAX_MODELS_PER_REQUEST, "requested": len(model_ids)},
        )
    for model_id in model_ids:
        if model_id not in MODEL_REGISTRY:
            return build_json_response(
                404,
                {"error": "unknown_model", "model": model_id, "availableModels": list(MODEL_REGISTRY)},
            )
        if not MODEL_REGISTRY[model_id]["enabled"]:
            return build_json_response(409, {"error": "model_not_enabled", "model": model_id})

    try:
        elevation_m = int(_first(query, "elevation", str(mountain["summitElevationM"])))
    except ValueError:
        return build_json_response(
            400,
            {"error": "invalid_elevation", "message": "elevation must be an integer"},
        )
    try:
        forecast_days = int(_first(query, "forecast_days", "7"))
    except ValueError:
        return build_json_response(
            400,
            {"error": "invalid_forecast_days", "message": "forecast_days must be an integer from 1 to 10"},
        )
    if not 1 <= forecast_days <= 10:
        return build_json_response(
            400,
            {"error": "invalid_forecast_days", "message": "forecast_days must be an integer from 1 to 10"},
        )
    include_pressure = _first(query, "pressure_levels", "true").lower() not in {"0", "false", "no"}

    fetched_by_model = {}
    with ThreadPoolExecutor(max_workers=min(MAX_MODELS_PER_REQUEST, len(model_ids))) as executor:
        futures = {
            executor.submit(_fetch_v2_model, mountain, model_id, elevation_m, forecast_days, include_pressure): model_id
            for model_id in model_ids
        }
        for future in as_completed(futures):
            model_id = futures[future]
            fetched_by_model[model_id] = future.result()

    # Keep request order stable even though model fetches run concurrently.
    model_data = {model_id: fetched_by_model[model_id] for model_id in model_ids}
    failed_models = [model_id for model_id, result in model_data.items() if result["status"] == "error"]
    successful_models = [model_id for model_id in model_ids if model_id not in failed_models]
    status = 502 if not successful_models else 200
    payload_status = "error" if not successful_models else "partial" if failed_models else "ok"
    if output_format == "ai":
        model_data = {
            model_id: _ai_model_view(source) if source["status"] == "ok" else source
            for model_id, source in model_data.items()
        }

    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    return build_json_response(
        status,
        {
            "schema_version": "2.0",
            "mode": "live",
            "status": payload_status,
            "format": output_format,
            "generated_at": generated_at,
            "mountain": {
                "id": mountain["id"],
                "name": mountain["name"],
                "latitude": mountain["latitude"],
                "longitude": mountain["longitude"],
                "summit_elevation_m": mountain["summitElevationM"],
                "timezone": mountain.get("timezone", "UTC"),
            },
            "requested_elevation_m": elevation_m,
            "forecast_days": forecast_days,
            "models": model_ids,
            "data_by_model": model_data,
            "errors": [
                {"model": model_id, "error": model_data[model_id].get("error")}
                for model_id in failed_models
            ],
        },
        cache_seconds=V2_CACHE_SECONDS if successful_models else 0,
    )


def v2_samples_response(query_string: str) -> tuple[int, dict[str, str], bytes]:
    query = parse_qs(query_string, keep_blank_values=True)
    config = load_config()
    mountains = config["mountains"]
    mountain_id = _first(query, "mountain").strip()
    if not mountain_id:
        return build_json_response(
            400,
            {"error": "missing_mountain", "availableMountains": [item["id"] for item in mountains]},
        )

    mountain = next((item for item in mountains if item["id"] == mountain_id), None)
    if mountain is None:
        return build_json_response(404, {"error": "unknown_mountain", "mountain": mountain_id})

    configured_samples = mountain.get("samples", [])
    samples_by_id = {sample["id"]: sample for sample in configured_samples}
    raw_samples = _first(query, "samples").strip()
    if not raw_samples:
        return build_json_response(
            400,
            {"error": "missing_samples", "availableSamples": list(samples_by_id)},
        )
    sample_ids = list(dict.fromkeys(item.strip() for item in raw_samples.split(",") if item.strip()))
    if not sample_ids:
        return build_json_response(
            400,
            {"error": "missing_samples", "availableSamples": list(samples_by_id)},
        )
    for sample_id in sample_ids:
        if sample_id not in samples_by_id:
            return build_json_response(
                404,
                {"error": "unknown_sample", "sample": sample_id, "availableSamples": list(samples_by_id)},
            )

    output_format = _first(query, "format", "full").strip().lower()
    if output_format not in {"full", "ai"}:
        return build_json_response(
            400,
            {"error": "invalid_format", "format": output_format, "availableFormats": ["full", "ai"]},
        )

    raw_models = _first(query, "models").strip()
    if raw_models:
        model_ids = list(dict.fromkeys(item.strip() for item in raw_models.split(",") if item.strip()))
    else:
        model_ids = [model_id for model_id, details in MODEL_REGISTRY.items() if details["enabled"]]
    if not model_ids:
        return build_json_response(400, {"error": "empty_models", "availableModels": list(MODEL_REGISTRY)})
    if len(model_ids) > MAX_MODELS_PER_REQUEST:
        return build_json_response(
            400,
            {"error": "too_many_models", "maximum": MAX_MODELS_PER_REQUEST, "requested": len(model_ids)},
        )
    for model_id in model_ids:
        if model_id not in MODEL_REGISTRY:
            return build_json_response(
                404,
                {"error": "unknown_model", "model": model_id, "availableModels": list(MODEL_REGISTRY)},
            )
        if not MODEL_REGISTRY[model_id]["enabled"]:
            return build_json_response(409, {"error": "model_not_enabled", "model": model_id})

    requested_count = len(sample_ids) * len(model_ids)
    if requested_count > MAX_SAMPLE_MODEL_REQUESTS:
        return build_json_response(
            400,
            {
                "error": "too_many_requests",
                "maximum": MAX_SAMPLE_MODEL_REQUESTS,
                "requested": requested_count,
            },
        )

    try:
        forecast_days = int(_first(query, "forecast_days", "7"))
    except ValueError:
        forecast_days = 0
    if not 1 <= forecast_days <= 10:
        return build_json_response(
            400,
            {"error": "invalid_forecast_days", "message": "forecast_days must be an integer from 1 to 10"},
        )
    include_pressure = _first(query, "pressure_levels", "true").lower() not in {"0", "false", "no"}

    fetched = {}
    with ThreadPoolExecutor(max_workers=min(MAX_SAMPLE_CONCURRENCY, requested_count)) as executor:
        futures = {}
        for sample_id in sample_ids:
            sample = samples_by_id[sample_id]
            forecast_location = {
                **mountain,
                "latitude": sample["latitude"],
                "longitude": sample["longitude"],
                "timezone": mountain.get("timezone", "UTC"),
            }
            for model_id in model_ids:
                future = executor.submit(
                    _fetch_v2_model,
                    forecast_location,
                    model_id,
                    sample["elevationM"],
                    forecast_days,
                    include_pressure,
                    timeout=SAMPLE_MODEL_TIMEOUT_SECONDS,
                    retry_429_attempts=SAMPLE_429_RETRY_ATTEMPTS,
                    max_retry_after_seconds=SAMPLE_MAX_RETRY_AFTER_SECONDS,
                )
                futures[future] = (sample_id, model_id)
        for future in as_completed(futures):
            fetched[futures[future]] = future.result()

    grid_seen_by_model = {model_id: {} for model_id in model_ids}
    data_by_sample = {}
    errors = []
    successes = 0
    for sample_id in sample_ids:
        sample = samples_by_id[sample_id]
        data_by_model = {}
        for model_id in model_ids:
            model_data = fetched[(sample_id, model_id)]
            grid_latitude = model_data.get("grid_latitude")
            grid_longitude = model_data.get("grid_longitude")
            grid_key = None
            grid_duplicate_of = None
            if grid_latitude is not None and grid_longitude is not None:
                grid_latitude = float(grid_latitude)
                grid_longitude = float(grid_longitude)
                grid_key = f"{model_id}:{grid_latitude:.5f}:{grid_longitude:.5f}"
                previous_samples = grid_seen_by_model[model_id]
                grid_duplicate_of = previous_samples.get((grid_latitude, grid_longitude))
                if grid_duplicate_of is None:
                    previous_samples[(grid_latitude, grid_longitude)] = sample_id
            model_data["grid_key"] = grid_key
            model_data["grid_duplicate_of"] = grid_duplicate_of
            if model_data.get("status") == "error":
                errors.append({"sample": sample_id, "model": model_id, "error": model_data.get("error")})
            else:
                successes += 1
                if output_format == "ai":
                    model_data = _ai_model_view(model_data)
            data_by_model[model_id] = model_data
        data_by_sample[sample_id] = {
            "sample": {
                "id": sample_id,
                "name": sample["name"],
                "requested_latitude": sample["latitude"],
                "requested_longitude": sample["longitude"],
                "requested_elevation_m": sample["elevationM"],
                "coordinate_source": sample.get("coordinateSource"),
                "coordinate_source_url": sample.get("coordinateSourceUrl"),
                "elevation_source": sample.get("elevationSource"),
                "elevation_source_url": sample.get("elevationSourceUrl"),
                "elevation_accuracy": sample.get("elevationAccuracy"),
            },
            "data_by_model": data_by_model,
        }

    failed_count = len(errors)
    status = "error" if successes == 0 else "partial" if failed_count else "ok"
    http_status = 502 if successes == 0 else 200
    payload = {
        "schema_version": "2.0",
        "mode": "live",
        "status": status,
        "format": output_format,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "mountain": {
            "id": mountain["id"],
            "name": mountain["name"],
            "latitude": mountain["latitude"],
            "longitude": mountain["longitude"],
            "summit_elevation_m": mountain["summitElevationM"],
            "timezone": mountain.get("timezone", "UTC"),
        },
        "samples": sample_ids,
        "forecast_days": forecast_days,
        "models": model_ids,
        "data_by_sample": data_by_sample,
        "errors": errors,
    }
    return build_json_response(
        http_status,
        payload,
        cache_seconds=V2_CACHE_SECONDS if status == "ok" else 0,
    )
