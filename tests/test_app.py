import importlib.util
import json
import threading
import time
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


def test_unified_app_routes_v2_mountain_forecast_with_source_metadata():
    fixture = {
        "fetchedAt": "2026-12-18T00:00:00Z",
        "byElevation": {
            "6740": {
                "sourceUrl": "https://www.mountain-forecast.com/peaks/Kawagebo/forecasts/6740",
                "periods": [
                    {
                        "date": "2026-12-18",
                        "period": "AM",
                        "hourLocal": 8,
                        "cloudBaseM": 3000,
                        "windSpeedKmh": 18,
                    }
                ],
            }
        },
        "raw": {"6740": "<html>private parser payload</html>"},
    }
    with patch("mlf.api_routes.fetch_mountain_forecast", return_value=fixture, create=True) as fetch:
        status, headers, body = _call("/api/v2/mountain-forecast", "mountain=meili")

    assert status.startswith("200")
    assert body["schema_version"] == "2.0"
    assert body["source"]["id"] == "mountain_forecast"
    assert body["source"]["elevation_m"] == 6740
    assert body["data"]["periods"][0]["period"] == "AM"
    assert body["data"]["periods"][0]["hour_local"] == 8
    assert body["data"]["periods"][0]["cloud_base_m"] == 3000
    assert body["data"]["periods"][0]["wind_speed_kmh"] == 18
    assert body["data"]["units"]["wind_speed_kmh"] == "km/h"
    assert "raw" not in body["data"]
    assert fetch.call_args.args[0]["mountainForecast"]["elevations"] == [6740]
    assert fetch.call_args.kwargs["timeout"] <= 8
    assert "s-maxage=600" in headers["Cache-Control"]


def test_v2_mountain_forecast_rejects_unsupported_elevation_before_fetch():
    with patch("mlf.api_routes.fetch_mountain_forecast", create=True) as fetch:
        status, _, body = _call(
            "/api/v2/mountain-forecast", "mountain=meili&elevation=3450"
        )

    assert status.startswith("400")
    assert body["error"] == "unsupported_elevation"
    fetch.assert_not_called()


def test_v2_mountain_forecast_validates_required_and_unknown_mountain():
    status, _, body = _call("/api/v2/mountain-forecast")
    assert status.startswith("400")
    assert body["error"] == "missing_mountain"

    status, _, body = _call("/api/v2/mountain-forecast", "mountain=unknown")
    assert status.startswith("404")
    assert body["error"] == "unknown_mountain"


def test_v2_mountain_forecast_rejects_non_integer_elevation():
    with patch("mlf.api_routes.fetch_mountain_forecast", create=True) as fetch:
        status, _, body = _call(
            "/api/v2/mountain-forecast", "mountain=meili&elevation=peak"
        )

    assert status.startswith("400")
    assert body["error"] == "invalid_elevation"
    fetch.assert_not_called()


def test_v2_mountain_forecast_returns_upstream_failure_without_caching():
    with patch(
        "mlf.api_routes.fetch_mountain_forecast",
        side_effect=RuntimeError("upstream unavailable"),
        create=True,
    ):
        status, headers, body = _call(
            "/api/v2/mountain-forecast", "mountain=meili&elevation=6740"
        )

    assert status.startswith("502")
    assert body["error"] == "upstream_unavailable"
    assert "no-store" in headers["Cache-Control"]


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


def test_v2_samples_returns_grouped_data_and_marks_duplicate_grids_in_request_order():
    def fetch(mountain, model_id, **kwargs):
        return {
            "status": "ok",
            "model": model_id,
            "requested_latitude": mountain["latitude"],
            "requested_longitude": mountain["longitude"],
            "requested_elevation_m": kwargs["elevation_m"],
            "grid_latitude": 28.5,
            "grid_longitude": 98.75,
            "returned_elevation_m": kwargs["elevation_m"] + 2,
            "hourly": {"time": ["t0"], "temperature_2m": [-5]},
            "missing_fields": {},
        }

    with patch("mlf.api_routes.fetch_model_forecast", side_effect=fetch) as mock_fetch:
        status, headers, body = _call(
            "/api/v2/samples",
            "mountain=meili&samples=feilaisi,kawagebo&models=ecmwf_ifs025&format=full",
        )

    assert status.startswith("200")
    assert body["schema_version"] == "2.0"
    assert body["mode"] == "live"
    assert body["status"] == "ok"
    assert body["samples"] == ["feilaisi", "kawagebo"]
    feilaisi = body["data_by_sample"]["feilaisi"]
    kawagebo = body["data_by_sample"]["kawagebo"]
    assert feilaisi["sample"]["requested_latitude"] == 28.4412
    assert feilaisi["data_by_model"]["ecmwf_ifs025"]["grid_duplicate_of"] is None
    assert kawagebo["data_by_model"]["ecmwf_ifs025"]["grid_duplicate_of"] == "feilaisi"
    assert kawagebo["data_by_model"]["ecmwf_ifs025"]["grid_key"] == "ecmwf_ifs025:28.50000:98.75000"
    assert mock_fetch.call_count == 2
    assert "s-maxage=600" in headers["Cache-Control"]


def test_v2_samples_builds_ai_view_and_preserves_hourly_time_axis():
    fixture = {
        "status": "ok",
        "model": "ecmwf_ifs025",
        "grid_latitude": 28.5,
        "grid_longitude": 98.75,
        "hourly": {"time": ["t0", "t1"], "temperature_2m": [-5, -6], "visibility": [10000, 9000]},
        "missing_fields": {"visibility": "unsupported_by_model"},
    }
    with patch("mlf.api_routes.fetch_model_forecast", return_value=fixture) as fetch:
        status, _, body = _call(
            "/api/v2/samples",
            "mountain=meili&samples=valley&models=ecmwf_ifs025&format=ai&forecast_days=1&pressure_levels=false",
        )

    assert status.startswith("200")
    model = body["data_by_sample"]["valley"]["data_by_model"]["ecmwf_ifs025"]
    assert model["hourly"]["time"] == ["t0", "t1"]
    assert model["hourly"]["temperature_2m"] == [-5, -6]
    assert "visibility" not in model["hourly"]
    assert model["omitted_fields"] == ["visibility"]
    assert fetch.call_args.args[0]["latitude"] == 28.46
    assert fetch.call_args.kwargs["elevation_m"] == 2245
    assert fetch.call_args.kwargs["forecast_days"] == 1
    assert fetch.call_args.kwargs["include_pressure_levels"] is False


def test_v2_samples_isolates_failures_and_returns_502_when_every_fetch_fails():
    def fetch(mountain, model_id, **kwargs):
        if mountain["latitude"] == 28.438631:
            raise RuntimeError("upstream unavailable")
        return {"status": "ok", "model": model_id, "grid_latitude": 28.5, "grid_longitude": 98.75,
                "hourly": {"time": ["t"]}, "missing_fields": {}}

    with patch("mlf.api_routes.fetch_model_forecast", side_effect=fetch):
        status, headers, body = _call(
            "/api/v2/samples",
            "mountain=meili&samples=feilaisi,kawagebo&models=ecmwf_ifs025",
        )
    assert status.startswith("200")
    assert body["status"] == "partial"
    assert body["data_by_sample"]["kawagebo"]["data_by_model"]["ecmwf_ifs025"]["status"] == "error"
    assert body["errors"][0]["sample"] == "kawagebo"
    assert headers["Cache-Control"] == "no-store"

    with patch("mlf.api_routes.fetch_model_forecast", side_effect=RuntimeError("offline")):
        status, headers, body = _call(
            "/api/v2/samples",
            "mountain=meili&samples=feilaisi&models=ecmwf_ifs025",
        )
    assert status.startswith("502")
    assert body["status"] == "error"
    assert headers["Cache-Control"] == "no-store"


def test_v2_samples_limits_concurrent_upstream_requests_to_four():
    lock = threading.Lock()
    active = 0
    maximum_active = 0

    def fetch(mountain, model_id, **kwargs):
        nonlocal active, maximum_active
        with lock:
            active += 1
            maximum_active = max(maximum_active, active)
        time.sleep(0.03)
        with lock:
            active -= 1
        return {"status": "ok", "model": model_id, "hourly": {"time": ["t"]}, "missing_fields": {}}

    with patch("mlf.api_routes.fetch_model_forecast", side_effect=fetch):
        status, _, body = _call(
            "/api/v2/samples",
            "mountain=meili&samples=feilaisi,kawagebo&format=full",
        )

    assert status.startswith("200")
    assert body["status"] == "ok"
    assert maximum_active <= 4


def test_v2_samples_rejects_invalid_requests_before_fetching():
    cases = [
        ("mountain=meili", 400, "missing_samples"),
        ("mountain=meili&samples=unknown", 404, "unknown_sample"),
        ("mountain=meili&samples=feilaisi&models=unknown", 404, "unknown_model"),
        ("mountain=meili&samples=feilaisi&models=ecmwf_aifs025", 409, "model_not_enabled"),
        ("mountain=meili&samples=feilaisi&format=compact", 400, "invalid_format"),
        ("mountain=meili&samples=feilaisi&forecast_days=11", 400, "invalid_forecast_days"),
        ("mountain=meili&samples=feilaisi,kawagebo,valley&models=ecmwf_ifs,ecmwf_ifs025,gfs_global", 400, "too_many_requests"),
    ]
    with patch("mlf.api_routes.fetch_model_forecast") as fetch:
        for query, expected_status, expected_error in cases:
            status, _, body = _call("/api/v2/samples", query)
            assert status.startswith(str(expected_status))
            assert body["error"] == expected_error
        fetch.assert_not_called()


def test_unified_app_returns_404_for_unknown_path():
    status, _, body = _call("/api/v2/anything")
    assert status.startswith("404")
    assert body["error"] == "not_found"
