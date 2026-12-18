from unittest.mock import patch

import pytest
import requests

from mlf.models import (
    MODEL_REGISTRY,
    ModelError,
    build_model_params,
    fetch_model_forecast,
    list_models,
    missing_field_reasons,
    ModelFetchError,
)


MOUNTAIN = {"latitude": 28.438, "longitude": 98.683, "timezone": "Asia/Shanghai"}


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        return self.response


class FakeSequenceSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        return self.responses.pop(0)


def test_registry_lists_deterministic_models_and_keeps_later_models_optional():
    assert {model["id"] for model in list_models(enabled_only=True)} == {
        "ecmwf_ifs",
        "ecmwf_ifs025",
        "gfs_global",
        "icon_global",
    }
    assert MODEL_REGISTRY["ecmwf_aifs025"]["enabled"] is False
    assert MODEL_REGISTRY["ecmwf_ifs025_ensemble"]["enabled"] is False


def test_ifs025_requests_requested_pressure_levels_and_radiation_semantics():
    params = build_model_params(MOUNTAIN, "ecmwf_ifs025")
    variables = set(params["hourly"].split(","))
    assert params["models"] == "ecmwf_ifs025"
    assert params["forecast_days"] == 7
    assert "cloud_cover_700hPa" in variables
    assert "relative_humidity_300hPa" in variables
    assert "shortwave_radiation" in variables
    assert "shortwave_radiation_instant" in variables


def test_ifs_hres_has_visibility_but_no_pressure_level_request():
    params = build_model_params(MOUNTAIN, "ecmwf_ifs")
    variables = set(params["hourly"].split(","))
    assert "visibility" in variables
    assert not any("hPa" in variable for variable in variables)
    assert missing_field_reasons("ecmwf_ifs")["cloud_cover_700hPa"] == "model_has_no_pressure_level_output"


def test_unverified_capabilities_are_reported_and_not_requested():
    params = build_model_params(MOUNTAIN, "gfs_global")
    variables = set(params["hourly"].split(","))
    assert not any("hPa" in variable for variable in variables)
    assert missing_field_reasons("gfs_global")["temperature_500hPa"] == "capability_not_verified"


@pytest.mark.parametrize("model_id", ["missing_model", "ecmwf_aifs025", "ecmwf_ifs025_ensemble"])
def test_unknown_and_disabled_models_are_rejected(model_id):
    with pytest.raises(ModelError):
        build_model_params(MOUNTAIN, model_id)


@pytest.mark.parametrize("days", [0, 11, "7"])
def test_forecast_days_are_bounded_and_integer(days):
    with pytest.raises(ModelError, match="forecast_days"):
        build_model_params(MOUNTAIN, "ecmwf_ifs025", forecast_days=days)


def test_fetch_model_forecast_returns_provenance_and_requested_missing_fields():
    response = {
        "latitude": 28.5,
        "longitude": 98.75,
        "elevation": 6542,
        "timezone": "Asia/Shanghai",
        "hourly_units": {"time": "iso8601", "temperature_2m": "°C"},
        "hourly": {"time": ["2026-12-18T00:00", "2026-12-18T01:00"], "temperature_2m": [-15, -16]},
    }
    session = FakeSession(FakeResponse(response))
    result = fetch_model_forecast(MOUNTAIN, "ecmwf_ifs", elevation_m=6740, session=session)
    assert result["status"] == "ok"
    assert result["model"] == "ecmwf_ifs"
    assert result["model_run_time"] is None
    assert result["model_run_time_reason"]
    assert result["requested_elevation_m"] == 6740
    assert result["returned_elevation_m"] == 6542
    assert result["grid_latitude"] == 28.5
    assert result["valid_time"] == response["hourly"]["time"]
    assert result["missing_fields"]["visibility"] == "upstream_omitted_field"
    assert session.calls[0]["params"]["elevation"] == 6740


def test_fetch_model_forecast_marks_disabled_pressure_fields_as_not_requested():
    response = {
        "hourly_units": {"time": "iso8601"},
        "hourly": {"time": ["2026-12-18T00:00"]},
    }
    result = fetch_model_forecast(
        MOUNTAIN,
        "ecmwf_ifs025",
        include_pressure_levels=False,
        session=FakeSession(FakeResponse(response)),
    )
    assert result["missing_fields"]["temperature_700hPa"] == "not_requested"


def test_fetch_model_forecast_wraps_upstream_failures():
    with pytest.raises(ModelFetchError, match="request failed"):
        fetch_model_forecast(MOUNTAIN, "ecmwf_ifs", session=FakeSession(FakeResponse({}, 503)))


def test_fetch_model_forecast_retries_one_429_after_retry_after_and_succeeds():
    payload = {
        "hourly_units": {"time": "iso8601"},
        "hourly": {"time": ["2026-12-18T00:00"]},
    }
    session = FakeSequenceSession(
        [
            FakeResponse({}, 429, headers={"Retry-After": "0.25"}),
            FakeResponse(payload),
        ]
    )

    with patch("time.sleep") as sleep:
        result = fetch_model_forecast(
            MOUNTAIN,
            "ecmwf_ifs",
            session=session,
            retry_429_attempts=1,
            max_retry_after_seconds=0.5,
        )

    assert result["status"] == "ok"
    assert len(session.calls) == 2
    sleep.assert_called_once_with(0.25)


def test_fetch_model_forecast_skips_429_retry_when_retry_after_exceeds_budget():
    session = FakeSequenceSession([FakeResponse({}, 429, headers={"Retry-After": "2"})])

    with pytest.raises(ModelFetchError) as exc_info:
        fetch_model_forecast(
            MOUNTAIN,
            "ecmwf_ifs",
            session=session,
            retry_429_attempts=1,
            max_retry_after_seconds=0.5,
        )

    assert exc_info.value.status_code == 429
    assert len(session.calls) == 1


def test_fetch_model_forecast_retries_only_once_for_repeated_429():
    session = FakeSequenceSession(
        [
            FakeResponse({}, 429, headers={"Retry-After": "0"}),
            FakeResponse({}, 429, headers={"Retry-After": "0"}),
        ]
    )

    with pytest.raises(ModelFetchError) as exc_info:
        fetch_model_forecast(
            MOUNTAIN,
            "ecmwf_ifs",
            session=session,
            retry_429_attempts=1,
            max_retry_after_seconds=0.5,
        )

    assert exc_info.value.status_code == 429
    assert len(session.calls) == 2

