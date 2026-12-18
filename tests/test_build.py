import json
from datetime import datetime, timedelta, timezone

from mlf.build import build_site
from mlf.fetch_ecmwf import FetchError as EcmwfFetchError

CFG = {
    "mountains": [
        {
            "id": "jade-dragon",
            "name": "玉龙雪山",
            "nameEn": "Jade Dragon Snow Mountain",
            "latitude": 27.10,
            "longitude": 100.18,
            "summitElevationM": 5596,
            "timezone": "Asia/Shanghai",
            "ecmwf": {"model": "ecmwf_ifs025", "elevations": [2000, 5000]},
            "mountainForecast": {"slug": "Jade-Dragon-Snow-Mountain", "elevations": [2000]},
        }
    ]
}

CFG_TWO = {
    "mountains": [
        CFG["mountains"][0],
        {
            "id": "meili",
            "name": "梅里雪山",
            "nameEn": "Meili Snow Mountain",
            "latitude": 28.438,
            "longitude": 98.683,
            "summitElevationM": 6740,
            "timezone": "Asia/Shanghai",
            "ecmwf": {"model": "ecmwf_ifs025", "elevations": [6000, 6740]},
            "mountainForecast": {"slug": "Kawagebo", "elevations": [6000, 6740]},
        },
    ]
}


def _fake_ec(mountain):
    start = datetime(2026, 12, 18, 0, 0)
    times = [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(48)]

    def item(elev):
        return {
            "latitude": 27.0,
            "longitude": 100.25,
            "timezone": "Asia/Shanghai",
            "elevation": elev,
            "hourly_units": {"time": "iso8601", "cloud_cover": "%", "temperature_2m": "°C"},
            "hourly": {
                "time": times,
                "cloud_cover": [10] * 48,
                "temperature_2m": [-5.0] * 48,
            },
        }

    return {
        "fetchedAt": "2026-12-18T04:00:00Z",
        "model": "ecmwf_ifs025",
        "raw": [],
        "byElevation": {str(e): item(e) for e in mountain["ecmwf"]["elevations"]},
    }


def _fake_mf(mountain):
    periods = []
    for day in ("2026-12-18", "2026-12-19"):
        for period, hour in (("AM", 8), ("PM", 14), ("night", 20)):
            periods.append(
                {
                    "date": day,
                    "period": period,
                    "hourLocal": hour,
                    "phrase": "clear",
                    "cloudBaseM": 5000,
                    "windSpeedKmh": 50,
                    "windDirection": "WSW",
                    "snowCm": None,
                    "rainMm": None,
                    "tempMaxC": -10,
                    "tempMinC": -15,
                    "tempChillC": -20,
                    "freezingLevelM": 3000,
                    "sunriseLocal": "08:03",
                    "sunsetLocal": "18:28",
                }
            )
    return {
        "fetchedAt": "2026-12-18T04:00:00Z",
        "raw": {},
        "byElevation": {
            str(e): {"sourceUrl": f"https://example.test/{e}", "periods": periods}
            for e in mountain["mountainForecast"]["elevations"]
        },
    }


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_build_site_writes_raw_api_and_history(tmp_path):
    now = datetime(2026, 12, 18, 4, 0, tzinfo=timezone.utc)
    meta = build_site(
        out_dir=tmp_path / "dist",
        history_dir=tmp_path / "dist" / "api" / "v1" / "history",
        raw_dir=tmp_path / "raw",
        config=CFG,
        now=now,
        fetch_ec=_fake_ec,
        fetch_mf=_fake_mf,
    )

    assert meta["runId"] == "20261218T0400Z"
    assert meta["sources"]["ecmwf"]["status"] == "ok"
    assert meta["sources"]["mountainForecast"]["status"] == "ok"
    assert meta["mountains"] == ["jade-dragon"]

    base = tmp_path / "dist" / "api" / "v1"
    assert _read(base / "meta.json")["runId"] == "20261218T0400Z"
    mountains = _read(base / "mountains.json")
    assert [m["id"] for m in mountains["mountains"]] == ["jade-dragon"]
    overview = _read(base / "mountains" / "jade-dragon.json")
    assert [e["elevationM"] for e in overview["elevations"]] == [2000, 5000]
    assert overview["elevations"][1]["mountainForecast"] == "not_available"
    assert not (base / "mountains" / "jade-dragon" / "astronomy.json").exists()

    level_2000 = _read(base / "mountains" / "jade-dragon" / "levels" / "2000.json")
    assert level_2000["sources"]["ecmwf"]["status"] == "ok"
    assert level_2000["sources"]["mountainForecast"]["status"] == "ok"
    assert len(level_2000["sources"]["ecmwf"]["hourly"]["time"]) == 48
    assert len(level_2000["sources"]["mountainForecast"]["periods"]) == 6
    assert "indices" not in level_2000
    assert "astronomy" not in level_2000

    level_5000 = _read(base / "mountains" / "jade-dragon" / "levels" / "5000.json")
    assert level_5000["sources"]["mountainForecast"]["status"] == "not_available"

    history_index = _read(base / "history" / "index.json")
    assert history_index["retentionDays"] == 15
    assert [s["runId"] for s in history_index["snapshots"]] == ["20261218T0400Z"]
    assert (base / "history" / "20261218T0400Z.json").exists()
    assert (tmp_path / "raw" / "20261218T0400Z" / "ecmwf-jade-dragon.json").exists()


def test_build_site_falls_back_to_stale_ec_data(tmp_path):
    now = datetime(2026, 12, 18, 4, 0, tzinfo=timezone.utc)
    build_site(
        out_dir=tmp_path / "dist",
        history_dir=tmp_path / "dist" / "api" / "v1" / "history",
        raw_dir=tmp_path / "raw",
        config=CFG,
        now=now,
        fetch_ec=_fake_ec,
        fetch_mf=_fake_mf,
    )

    def failing_ec(mountain):
        raise EcmwfFetchError("open-meteo down")

    later = datetime(2026, 12, 19, 4, 0, tzinfo=timezone.utc)
    meta = build_site(
        out_dir=tmp_path / "dist",
        history_dir=tmp_path / "dist" / "api" / "v1" / "history",
        raw_dir=tmp_path / "raw",
        config=CFG,
        now=later,
        fetch_ec=failing_ec,
        fetch_mf=_fake_mf,
    )

    assert meta["sources"]["ecmwf"]["status"] == "stale"
    assert meta["sources"]["mountainForecast"]["status"] == "ok"
    level_2000 = _read(tmp_path / "dist" / "api" / "v1" / "mountains" / "jade-dragon" / "levels" / "2000.json")
    assert level_2000["sources"]["ecmwf"]["status"] == "stale"
    assert len(level_2000["sources"]["ecmwf"]["hourly"]["time"]) == 48
    history_index = _read(tmp_path / "dist" / "api" / "v1" / "history" / "index.json")
    assert len(history_index["snapshots"]) == 2


def test_build_site_handles_multiple_mountains_and_partial_failure(tmp_path):
    def flaky_ec(mountain):
        if mountain["id"] == "meili":
            raise EcmwfFetchError("open-meteo down for meili")
        return _fake_ec(mountain)

    now = datetime(2026, 12, 18, 4, 0, tzinfo=timezone.utc)
    meta = build_site(
        out_dir=tmp_path / "dist",
        history_dir=tmp_path / "dist" / "api" / "v1" / "history",
        raw_dir=tmp_path / "raw",
        config=CFG_TWO,
        now=now,
        fetch_ec=flaky_ec,
        fetch_mf=_fake_mf,
    )

    assert meta["mountains"] == ["jade-dragon", "meili"]
    assert meta["sources"]["ecmwf"]["status"] == "partial"
    assert meta["sources"]["ecmwf"]["mountains"] == {"jade-dragon": "ok", "meili": "error"}
    assert meta["sources"]["mountainForecast"]["status"] == "ok"

    base = tmp_path / "dist" / "api" / "v1"
    meili_6000 = _read(base / "mountains" / "meili" / "levels" / "6000.json")
    assert meili_6000["sources"]["ecmwf"]["status"] == "error"
    assert meili_6000["sources"]["mountainForecast"]["status"] == "ok"
    jade_2000 = _read(base / "mountains" / "jade-dragon" / "levels" / "2000.json")
    assert jade_2000["sources"]["ecmwf"]["status"] == "ok"
    assert [m["id"] for m in _read(base / "mountains.json")["mountains"]] == ["jade-dragon", "meili"]
