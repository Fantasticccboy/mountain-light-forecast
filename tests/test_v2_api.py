import importlib.util
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import requests


def _start_server():
    path = Path(__file__).resolve().parents[1] / "api" / "v2" / "forecast.py"
    spec = importlib.util.spec_from_file_location("vercel_v2_forecast", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, module


def test_v2_forecast_requires_model_and_lists_choices():
    server, _ = _start_server()
    try:
        response = requests.get(f"http://127.0.0.1:{server.server_port}/api/v2/forecast?mountain=meili", timeout=5)
        assert response.status_code == 400
        assert response.json()["error"] == "missing_model"
        assert "ecmwf_ifs025" in response.json()["availableModels"]
        assert response.headers["Cache-Control"] == "no-store"
    finally:
        server.shutdown()
        server.server_close()


def test_v2_forecast_returns_v2_schema_and_cache_headers():
    server, module = _start_server()
    fixture = {
        "status": "ok",
        "model": "ecmwf_ifs025",
        "hourly": {"time": ["2026-12-18T00:00"]},
        "missing_fields": {},
    }
    try:
        with patch.object(module, "fetch_model_forecast", return_value=fixture) as fetch:
            response = requests.get(
                f"http://127.0.0.1:{server.server_port}/api/v2/forecast?mountain=meili&model=ecmwf_ifs025&elevation=6740",
                timeout=5,
            )
        assert response.status_code == 200
        body = response.json()
        assert body["schema_version"] == "2.0"
        assert body["mountain"]["id"] == "meili"
        assert body["data"] == fixture
        assert response.headers["Access-Control-Allow-Origin"] == "*"
        assert "s-maxage=600" in response.headers["Cache-Control"]
        assert fetch.call_args.kwargs["elevation_m"] == 6740
    finally:
        server.shutdown()
        server.server_close()


def test_v2_forecast_rejects_disabled_model():
    server, _ = _start_server()
    try:
        response = requests.get(
            f"http://127.0.0.1:{server.server_port}/api/v2/forecast?mountain=meili&model=ecmwf_aifs025",
            timeout=5,
        )
        assert response.status_code == 409
        assert response.json()["error"] == "model_not_enabled"
    finally:
        server.shutdown()
        server.server_close()
