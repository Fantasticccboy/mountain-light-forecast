from datetime import datetime, timezone

from mlf.fetch_ecmwf import FetchError as EcmwfFetchError
from mlf.fetch_mountain_forecast import FetchError as MfFetchError
from mlf.live import build_live_payload

MOUNTAIN = {
    "id": "jade-dragon",
    "name": "玉龙雪山",
    "nameEn": "Jade Dragon Snow Mountain",
    "latitude": 27.10,
    "longitude": 100.18,
    "summitElevationM": 5596,
    "timezone": "Asia/Shanghai",
    "ecmwf": {"model": "ecmwf_ifs025", "elevations": [2000, 2500, 5000]},
    "mountainForecast": {"slug": "Jade-Dragon-Snow-Mountain", "elevations": [2000, 5000]},
    "astronomy": {"moonMinAltitudeDeg": 10, "sunMaxAltitudeDeg": -6, "moonMinIlluminationPct": 60},
}
NOW = datetime(2026, 12, 18, 5, 12, 33, tzinfo=timezone.utc)


def _fake_ec(mountain):
    elevations = mountain["ecmwf"]["elevations"]
    assert len(elevations) == 1  # 实时接口只抓请求的那一个海拔
    return {
        "fetchedAt": "2026-12-18T05:12:32Z",
        "model": "ecmwf_ifs025",
        "raw": [],
        "byElevation": {
            str(e): {
                "latitude": 27.0,
                "longitude": 100.25,
                "timezone": "Asia/Shanghai",
                "elevation": e,
                "hourly_units": {"time": "iso8601"},
                "hourly": {"time": ["2026-12-18T00:00"], "cloud_cover": [10]},
            }
            for e in elevations
        },
    }


def _fake_mf(mountain):
    elevations = mountain["mountainForecast"]["elevations"]
    return {
        "fetchedAt": "2026-12-18T05:12:33Z",
        "raw": {},
        "byElevation": {
            str(e): {"sourceUrl": f"https://example.test/{e}", "periods": [{"date": "2026-12-18", "period": "AM"}]}
            for e in elevations
        },
    }


def test_live_returns_raw_sources_only():
    status, payload = build_live_payload(MOUNTAIN, 5000, fetch_ec=_fake_ec, fetch_mf=_fake_mf, now=NOW)
    assert status == 200
    assert payload["mode"] == "live"
    assert payload["elevationM"] == 5000
    assert payload["generatedAt"] == "2026-12-18T05:12:33Z"
    assert payload["sources"]["ecmwf"]["status"] == "ok"
    assert payload["sources"]["ecmwf"]["hourly"]["cloud_cover"] == [10]
    assert payload["sources"]["mountainForecast"]["status"] == "ok"
    assert payload["sources"]["mountainForecast"]["periods"][0]["period"] == "AM"
    assert "indices" not in payload
    assert "astronomy" not in payload
    assert payload["notice"]


def test_live_elevation_not_published_by_mf():
    called = []

    def fake_mf(mountain):
        called.append(mountain)
        return _fake_mf(mountain)

    status, payload = build_live_payload(MOUNTAIN, 2500, fetch_ec=_fake_ec, fetch_mf=fake_mf, now=NOW)
    assert status == 200
    assert payload["sources"]["ecmwf"]["status"] == "ok"
    assert payload["sources"]["mountainForecast"]["status"] == "not_available"
    assert called == []


def test_live_unknown_elevation_returns_404():
    status, payload = build_live_payload(MOUNTAIN, 9999, fetch_ec=_fake_ec, fetch_mf=_fake_mf, now=NOW)
    assert status == 404
    assert payload["error"] == "unknown_elevation"
    assert 5000 in payload["availableElevations"]


def test_live_single_source_failure_returns_200_with_error_source():
    def failing_mf(mountain):
        raise MfFetchError("mountain-forecast down")

    status, payload = build_live_payload(MOUNTAIN, 5000, fetch_ec=_fake_ec, fetch_mf=failing_mf, now=NOW)
    assert status == 200
    assert payload["sources"]["ecmwf"]["status"] == "ok"
    assert payload["sources"]["mountainForecast"]["status"] == "error"
    assert "mountain-forecast down" in payload["sources"]["mountainForecast"]["error"]


def test_live_both_sources_failure_returns_502():
    def failing_ec(mountain):
        raise EcmwfFetchError("open-meteo down")

    def failing_mf(mountain):
        raise MfFetchError("mountain-forecast down")

    status, payload = build_live_payload(MOUNTAIN, 5000, fetch_ec=failing_ec, fetch_mf=failing_mf, now=NOW)
    assert status == 502
    assert payload["error"] == "upstream_unavailable"
    assert payload["sources"]["ecmwf"]["status"] == "error"
    assert payload["sources"]["mountainForecast"]["status"] == "error"


def test_vercel_handler_module_exposes_handler():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "api" / "live.py"
    spec = importlib.util.spec_from_file_location("vercel_live", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert hasattr(module, "handler")


def _start_handler_server():
    import importlib.util
    import threading
    from http.server import ThreadingHTTPServer
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "api" / "live.py"
    spec = importlib.util.spec_from_file_location("vercel_live_server", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_handler_requires_mountain_and_elevation():
    import requests

    server = _start_handler_server()
    try:
        base = f"http://127.0.0.1:{server.server_port}/api/live"
        missing = requests.get(f"{base}?elevation=5000", timeout=5)
        assert missing.status_code == 400
        assert missing.json()["error"] == "missing_mountain"
        assert missing.json()["availableMountains"] == ["jade-dragon", "meili"]
        assert missing.headers["Access-Control-Allow-Origin"] == "*"

        missing_elevation = requests.get(f"{base}?mountain=jade-dragon", timeout=5)
        assert missing_elevation.status_code == 400
        assert missing_elevation.json()["error"] == "invalid_elevation"

        unknown_mountain = requests.get(f"{base}?mountain=unknown&elevation=5000", timeout=5)
        assert unknown_mountain.status_code == 404
        assert unknown_mountain.json()["error"] == "unknown_mountain"
    finally:
        server.shutdown()
        server.server_close()
