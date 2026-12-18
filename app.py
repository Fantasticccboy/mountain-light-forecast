"""Unified Vercel WSGI entrypoint for V1 and V2 API routes."""

from __future__ import annotations

import sys
from http import HTTPStatus
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from mlf.api_routes import (  # noqa: E402
    live_response,
    v2_forecast_response,
    v2_live_response,
    v2_mountain_forecast_response,
    v2_samples_response,
)
from mlf.http_responses import build_json_response  # noqa: E402

ROUTES = {
    "/api/live": live_response,
    "/api/v2/live": v2_live_response,
    "/api/v2/forecast": v2_forecast_response,
    "/api/v2/mountain-forecast": v2_mountain_forecast_response,
    "/api/v2/samples": v2_samples_response,
}


def application(environ, start_response):
    path = environ.get("PATH_INFO", "") or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    route = ROUTES.get(path)
    if route is None:
        status, headers, body = build_json_response(
            404,
            {"error": "not_found", "path": path, "availablePaths": list(ROUTES)},
        )
    else:
        status, headers, body = route(environ.get("QUERY_STRING", ""))

    reason = HTTPStatus(status).phrase
    start_response(f"{status} {reason}", list(headers.items()))
    return [body]
