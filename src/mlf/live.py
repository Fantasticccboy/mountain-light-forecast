from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from .fetch_ecmwf import fetch_ecmwf
from .fetch_mountain_forecast import fetch_mountain_forecast

LIVE_CACHE_SECONDS = 600
NOTICE_TEMPLATE = "实时接口仅返回两源原始数据；静态快照请使用 api/v1/mountains/{mountain}/levels/{elevation}.json"


def _ec_source(mountain: dict, elevation: int, fetch_ec) -> dict:
    single = {**mountain, "ecmwf": {**mountain["ecmwf"], "elevations": [elevation]}}
    try:
        result = fetch_ec(single)
        item = result["byElevation"][str(elevation)]
    except Exception as exc:  # noqa: BLE001 - 实时接口按源返回错误，不中断另一源
        return {"status": "error", "elevationM": elevation, "error": str(exc)}
    return {
        "status": "ok",
        "fetchedAt": result["fetchedAt"],
        "model": result["model"],
        "elevationM": elevation,
        "grid": {
            "latitude": item.get("latitude"),
            "longitude": item.get("longitude"),
            "timezone": item.get("timezone"),
        },
        "hourlyUnits": item.get("hourly_units", {}),
        "hourly": item.get("hourly", {}),
    }


def _mf_source(mountain: dict, elevation: int, native: bool, fetch_mf) -> dict:
    if not native:
        return {"status": "not_available", "elevationM": elevation, "reason": "该来源未发布此海拔"}
    single = {**mountain, "mountainForecast": {**mountain["mountainForecast"], "elevations": [elevation]}}
    try:
        result = fetch_mf(single)
        item = result["byElevation"][str(elevation)]
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "elevationM": elevation, "error": str(exc)}
    return {
        "status": "ok",
        "elevationM": elevation,
        "fetchedAt": result["fetchedAt"],
        "sourceUrl": item.get("sourceUrl"),
        "periods": item.get("periods", []),
    }


def build_live_payload(
    mountain: dict,
    elevation: int,
    *,
    fetch_ec=fetch_ecmwf,
    fetch_mf=fetch_mountain_forecast,
    now: datetime | None = None,
) -> tuple[int, dict]:
    ec_elevations = mountain["ecmwf"]["elevations"]
    mf_elevations = mountain["mountainForecast"]["elevations"]
    available = sorted(set(ec_elevations) | set(mf_elevations))
    if elevation not in available:
        return 404, {
            "error": "unknown_elevation",
            "elevationM": elevation,
            "availableElevations": available,
        }

    native = elevation in mf_elevations
    with ThreadPoolExecutor(max_workers=2) as pool:
        ec_future = pool.submit(_ec_source, mountain, elevation, fetch_ec)
        mf_future = pool.submit(_mf_source, mountain, elevation, native, fetch_mf)
        ec_source = ec_future.result()
        mf_source = mf_future.result()

    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    generated_at = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    if ec_source["status"] == "error" and mf_source["status"] == "error":
        return 502, {
            "error": "upstream_unavailable",
            "generatedAt": generated_at,
            "sources": {"ecmwf": ec_source, "mountainForecast": mf_source},
        }

    return 200, {
        "schemaVersion": "1.0",
        "mode": "live",
        "generatedAt": generated_at,
        "elevationM": elevation,
        "mountain": {
            "id": mountain["id"],
            "name": mountain["name"],
            "latitude": mountain["latitude"],
            "longitude": mountain["longitude"],
            "summitElevationM": mountain["summitElevationM"],
            "timezone": mountain.get("timezone", "Asia/Shanghai"),
        },
        "sources": {"ecmwf": ec_source, "mountainForecast": mf_source},
        "notice": NOTICE_TEMPLATE.format(mountain=mountain["id"], elevation=elevation),
    }
