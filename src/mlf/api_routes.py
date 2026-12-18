"""Route handlers shared by Vercel file handlers and the unified WSGI entrypoint."""

from __future__ import annotations

from urllib.parse import parse_qs

from mlf.config import load_config
from mlf.http_responses import build_json_response
from mlf.live import LIVE_CACHE_SECONDS, build_live_payload
from mlf.models import MODEL_REGISTRY, ModelError, ModelFetchError, fetch_model_forecast

V2_CACHE_SECONDS = 600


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
