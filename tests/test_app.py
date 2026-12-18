import importlib.util
import json
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def _load_app():
    spec = importlib.util.spec_from_file_location("unified_app", ROOT / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _call(path: str, query_string: str = ""):
    module = _load_app()
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    environ = {"PATH_INFO": path, "QUERY_STRING": query_string, "REQUEST_METHOD": "GET"}
    body = b"".join(module.application(environ, start_response))
    return captured["status"], captured["headers"], json.loads(body)


def test_unified_app_routes_v1_live():
    status, headers, body = _call("/api/live", "elevation=5000")
    assert status.startswith("400")
    assert body["error"] == "missing_mountain"
    assert headers["Access-Control-Allow-Origin"] == "*"


def test_unified_app_routes_v2_forecast():
    fixture = {
        "status": "ok",
        "model": "ecmwf_ifs025",
        "hourly": {"time": ["2026-12-18T00:00"]},
        "missing_fields": {},
    }
    with patch("mlf.api_routes.fetch_model_forecast", return_value=fixture):
        status, headers, body = _call(
            "/api/v2/forecast",
            "mountain=meili&model=ecmwf_ifs025&elevation=6740",
        )
    assert status.startswith("200")
    assert body["schema_version"] == "2.0"
    assert body["data"] == fixture
    assert "s-maxage=600" in headers["Cache-Control"]


def test_unified_app_returns_404_for_unknown_path():
    status, _, body = _call("/api/v2/anything")
    assert status.startswith("404")
    assert body["error"] == "not_found"
