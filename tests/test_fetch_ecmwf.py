import pytest
import requests

from mlf.fetch_ecmwf import (
    HOURLY_VARIABLES,
    FetchError,
    build_params,
    fetch_ecmwf,
)

MOUNTAIN = {
    "id": "jade-dragon",
    "latitude": 27.10,
    "longitude": 100.18,
    "timezone": "Asia/Shanghai",
    "ecmwf": {"model": "ecmwf_ifs025", "elevations": [2000, 5000]},
}


def _payload(elevations=(2000, 5000)):
    return [
        {
            "latitude": 27.0,
            "longitude": 100.25,
            "timezone": "Asia/Shanghai",
            "elevation": float(e),
            "hourly_units": {"time": "iso8601", "temperature_2m": "°C"},
            "hourly": {"time": ["2026-12-18T00:00"], "temperature_2m": [1.5]},
        }
        for e in elevations
    ]


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        return self.response


def test_build_params_repeats_coordinates_per_elevation():
    params = build_params(MOUNTAIN)
    assert params["latitude"] == "27.1,27.1"
    assert params["longitude"] == "100.18,100.18"
    assert params["elevation"] == "2000,5000"
    assert params["models"] == "ecmwf_ifs025"
    assert params["forecast_days"] == 10
    assert params["timezone"] == "Asia/Shanghai"
    assert len(params["hourly"].split(",")) == len(HOURLY_VARIABLES)
    assert {"temperature_2m", "cloud_cover", "sunshine_duration", "precipitation", "weather_code"} <= set(
        params["hourly"].split(",")
    )


def test_fetch_ecmwf_maps_elevations():
    session = FakeSession(FakeResponse(_payload()))
    result = fetch_ecmwf(MOUNTAIN, session=session)
    assert set(result["byElevation"]) == {"2000", "5000"}
    assert result["model"] == "ecmwf_ifs025"
    assert result["byElevation"]["5000"]["hourly"]["temperature_2m"] == [1.5]
    assert len(session.calls) == 1
    assert session.calls[0]["url"].startswith("https://api.open-meteo.com/")


def test_fetch_ecmwf_raises_on_missing_elevation():
    session = FakeSession(FakeResponse(_payload(elevations=(2000,))))
    with pytest.raises(FetchError, match="missing elevations"):
        fetch_ecmwf(MOUNTAIN, session=session)


def test_fetch_ecmwf_raises_on_upstream_error_payload():
    session = FakeSession(FakeResponse({"error": True, "reason": "bad request"}))
    with pytest.raises(FetchError, match="bad request"):
        fetch_ecmwf(MOUNTAIN, session=session)


def test_fetch_ecmwf_raises_on_http_error():
    session = FakeSession(FakeResponse({}, status_code=500))
    with pytest.raises(FetchError, match="Open-Meteo request failed"):
        fetch_ecmwf(MOUNTAIN, session=session)
