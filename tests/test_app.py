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


def test_unified_app_routes_v2_live_and_builds_ai_from_fetched_series():
    fixture = {
        "status": "ok",
        "source": "Open-Meteo",
        "model": "ecmwf_ifs025",
        "model_name": "ECMWF IFS 0.25°",
        "hourly": {
            "time": ["2026-12-18T00:00", "2026-12-18T01:00"],
            "cloud_cover": [20, 30],
            "temperature_2m": [-10, -11],
            "visibility": [10000, 9000],
        },
        "missing_fields": {"visibility": "unsupported_by_model"},
        "warnings": [],
    }
    with patch("mlf.api_routes.fetch_model_forecast", return_value=fixture) as fetch:
        status, headers, body = _call(
            "/api/v2/live",
            "mountain=meili&models=ecmwf_ifs025&format=ai&elevation=6740",
        )
    assert status.startswith("200")
    assert body["schema_version"] == "2.0"
    assert body["format"] == "ai"
    model = body["data_by_model"]["ecmwf_ifs025"]
    assert model["hourly"]["temperature_2m"] == [-10, -11]
    assert "visibility" not in model["hourly"]
    assert "visibility" in model["omitted_fields"]
    assert fetch.call_count == 1
    assert "s-maxage=600" in headers["Cache-Control"]


def test_v2_live_full_preserves_raw_hourly_data():
    fixture = {
        "status": "ok",
        "model": "ecmwf_ifs",
        "hourly": {"time": ["2026-12-18T00:00"], "visibility": [12000], "temperature_2m": [-8]},
        "missing_fields": {},
    }
    with patch("mlf.api_routes.fetch_model_forecast", return_value=fixture):
        status, _, body = _call("/api/v2/live", "mountain=jade-dragon&models=ecmwf_ifs&format=full")
    assert status.startswith("200")
    assert body["format"] == "full"
    assert body["data_by_model"]["ecmwf_ifs"]["hourly"] == fixture["hourly"]
    assert "omitted_fields" not in body["data_by_model"]["ecmwf_ifs"]


def test_v2_live_isolates_model_errors_and_marks_partial_success():
    def fetch(mountain, model_id, **kwargs):
        if model_id == "gfs_global":
            raise RuntimeError("upstream timeout")
        return {"status": "ok", "model": model_id, "hourly": {"time": ["t"]}, "missing_fields": {}}

    with patch("mlf.api_routes.fetch_model_forecast", side_effect=fetch):
        status, _, body = _call(
            "/api/v2/live",
            "mountain=meili&models=ecmwf_ifs,gfs_global&format=full",
        )
    assert status.startswith("200")
    assert body["status"] == "partial"
    assert body["data_by_model"]["gfs_global"]["status"] == "error"
    assert body["data_by_model"]["ecmwf_ifs"]["status"] == "ok"
    assert body["errors"][0]["model"] == "gfs_global"


def test_v2_live_defaults_to_all_enabled_deterministic_models():
    fixture = {"status": "ok", "hourly": {"time": ["t"]}, "missing_fields": {}}
    with patch("mlf.api_routes.fetch_model_forecast", return_value=fixture) as fetch:
        status, _, body = _call("/api/v2/live", "mountain=meili&format=full")
    assert status.startswith("200")
    assert body["models"] == ["ecmwf_ifs", "ecmwf_ifs025", "gfs_global", "icon_global"]
    assert fetch.call_count == 4


def test_v2_live_rejects_unknown_model_before_fetching():
    with patch("mlf.api_routes.fetch_model_forecast") as fetch:
        status, _, body = _call("/api/v2/live", "mountain=meili&models=unknown")
    assert status.startswith("404")
    assert body["error"] == "unknown_model"
    fetch.assert_not_called()


def test_v2_live_validates_format_and_forecast_window():
    status, _, body = _call("/api/v2/live", "mountain=meili&format=compact")
    assert status.startswith("400")
    assert body["error"] == "invalid_format"

    status, _, body = _call("/api/v2/live", "mountain=meili&forecast_days=99")
    assert status.startswith("400")
    assert body["error"] == "invalid_forecast_days"


def test_unified_app_returns_404_for_unknown_path():
    status, _, body = _call("/api/v2/anything")
    assert status.startswith("404")
    assert body["error"] == "not_found"
