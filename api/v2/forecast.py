from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from mlf.config import load_config  # noqa: E402
from mlf.models import MODEL_REGISTRY, ModelError, ModelFetchError, fetch_model_forecast  # noqa: E402

CACHE_SECONDS = 600


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        query = parse_qs(urlparse(self.path).query)
        config = load_config()
        mountains = config["mountains"]
        mountain_id = (query.get("mountain") or [""])[0].strip()
        model_id = (query.get("model") or [""])[0].strip()
        if not mountain_id:
            self._send(400, {"error": "missing_mountain", "availableMountains": [m["id"] for m in mountains]})
            return
        if not model_id:
            self._send(400, {"error": "missing_model", "availableModels": list(MODEL_REGISTRY)})
            return

        mountain = next((item for item in mountains if item["id"] == mountain_id), None)
        if mountain is None:
            self._send(404, {"error": "unknown_mountain", "mountain": mountain_id})
            return
        if model_id not in MODEL_REGISTRY:
            self._send(404, {"error": "unknown_model", "model": model_id, "availableModels": list(MODEL_REGISTRY)})
            return
        if not MODEL_REGISTRY[model_id]["enabled"]:
            self._send(409, {"error": "model_not_enabled", "model": model_id})
            return

        raw_elevation = (query.get("elevation") or [str(mountain["summitElevationM"])])[0]
        try:
            elevation_m = int(raw_elevation)
        except ValueError:
            self._send(400, {"error": "invalid_elevation", "message": "elevation must be an integer"})
            return
        raw_days = (query.get("forecast_days") or ["7"])[0]
        try:
            forecast_days = int(raw_days)
        except ValueError:
            self._send(400, {"error": "invalid_forecast_days", "message": "forecast_days must be an integer from 1 to 10"})
            return
        include_pressure = (query.get("pressure_levels") or ["true"])[0].lower() not in {"0", "false", "no"}

        try:
            source = fetch_model_forecast(
                mountain,
                model_id,
                elevation_m=elevation_m,
                forecast_days=forecast_days,
                include_pressure_levels=include_pressure,
            )
        except ModelError as exc:
            self._send(400, {"error": "invalid_request", "message": str(exc)})
            return
        except ModelFetchError as exc:
            self._send(502, {"error": "upstream_unavailable", "model": model_id, "message": str(exc)}, cache_seconds=0)
            return

        self._send(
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
            cache_seconds=CACHE_SECONDS,
        )

    def _send(self, status: int, payload: dict, *, cache_seconds: int = 0) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        if cache_seconds:
            cache_value = f"s-maxage={cache_seconds}, stale-while-revalidate=300"
            self.send_header("Cache-Control", f"public, {cache_value}")
            self.send_header("Vercel-CDN-Cache-Control", cache_value)
            self.send_header("CDN-Cache-Control", cache_value)
        else:
            self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
