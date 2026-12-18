from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import load_config
from .fetch_ecmwf import fetch_ecmwf
from .fetch_mountain_forecast import fetch_mountain_forecast
from .history import RETENTION_DAYS, load_latest_snapshot, record_snapshot

SCHEMA_VERSION = "1.0"


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _aggregate(statuses: dict[str, dict]) -> dict:
    names = [item.get("status") for item in statuses.values()]
    if names and all(name == "ok" for name in names):
        status = "ok"
    elif names and all(name == "error" for name in names):
        status = "error"
    elif any(name == "error" for name in names):
        status = "partial"
    elif any(name == "stale" for name in names):
        status = "stale"
    else:
        status = "error"
    errors = [
        {"mountain": mountain_id, "error": item["error"]}
        for mountain_id, item in statuses.items()
        if item.get("error")
    ]
    return {
        "status": status,
        "mountains": {mountain_id: item.get("status") for mountain_id, item in statuses.items()},
        "errors": errors,
    }


def _load_previous_sources(prev_snapshot: dict | None, mountain_id: str) -> dict[int, dict]:
    if not prev_snapshot:
        return {}
    levels = prev_snapshot.get("mountains", {}).get(mountain_id, {}).get("levels", {})
    return {int(elev): payload.get("sources", {}) for elev, payload in levels.items()}


def _resolve_ec(mountain: dict, prev_sources: dict[int, dict], fetch_ec):
    try:
        ec = fetch_ec(mountain)
    except Exception as exc:  # noqa: BLE001 - 单源失败要降级而不是中断
        by_elevation: dict[int, dict] = {}
        for elev, sources in prev_sources.items():
            old = sources.get("ecmwf") or {}
            if old.get("status") in ("ok", "stale") and old.get("hourly"):
                item = {
                    "elevation": elev,
                    "hourly_units": old.get("hourlyUnits", {}),
                    "hourly": old["hourly"],
                    "timezone": old.get("timezone"),
                    "latitude": old.get("grid", {}).get("latitude"),
                    "longitude": old.get("grid", {}).get("longitude"),
                }
                by_elevation[elev] = {
                    "status": "stale",
                    "fetchedAt": old.get("fetchedAt"),
                    "model": old.get("model"),
                    "item": item,
                }
        status = {
            "status": "stale" if by_elevation else "error",
            "fetchedAt": next((item["fetchedAt"] for item in by_elevation.values()), None),
            "error": str(exc),
        }
        return status, by_elevation, None

    by_elevation = {
        int(elev): {"status": "ok", "fetchedAt": ec["fetchedAt"], "model": ec["model"], "item": item}
        for elev, item in ec["byElevation"].items()
    }
    status = {"status": "ok", "fetchedAt": ec["fetchedAt"], "model": ec["model"]}
    return status, by_elevation, ec.get("raw")


def _resolve_mf(mountain: dict, prev_sources: dict[int, dict], fetch_mf):
    try:
        mf = fetch_mf(mountain)
    except Exception as exc:  # noqa: BLE001
        by_elevation: dict[int, dict] = {}
        for elev, sources in prev_sources.items():
            old = sources.get("mountainForecast") or {}
            if old.get("status") in ("ok", "stale") and old.get("periods"):
                by_elevation[elev] = {**old, "status": "stale"}
        status = {
            "status": "stale" if by_elevation else "error",
            "fetchedAt": next((item.get("fetchedAt") for item in by_elevation.values()), None),
            "error": str(exc),
        }
        return status, by_elevation, None

    by_elevation = {
        int(elev): {"status": "ok", "fetchedAt": mf["fetchedAt"], **data}
        for elev, data in mf["byElevation"].items()
    }
    status = {"status": "ok", "fetchedAt": mf["fetchedAt"]}
    return status, by_elevation, mf.get("raw")


def _write_raw(raw_run_dir: Path, mountain_id: str, ec_raw, mf_raw) -> None:
    if ec_raw is not None:
        _write_json(raw_run_dir / f"ecmwf-{mountain_id}.json", ec_raw)
    for elev, html in (mf_raw or {}).items():
        path = raw_run_dir / f"mountain-forecast-{mountain_id}-{elev}.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")


def _ec_output(elevation: int, source: dict) -> dict:
    item = source["item"]
    return {
        "status": source["status"],
        "fetchedAt": source.get("fetchedAt"),
        "model": source.get("model"),
        "elevationM": elevation,
        "grid": {
            "latitude": item.get("latitude"),
            "longitude": item.get("longitude"),
            "timezone": item.get("timezone"),
        },
        "hourlyUnits": item.get("hourly_units", {}),
        "hourly": item.get("hourly", {}),
    }


def _build_level(
    mountain: dict,
    elevation: int,
    ec_by_elevation: dict[int, dict],
    mf_by_elevation: dict[int, dict],
    run_id: str,
    generated_at: str,
) -> dict:
    mid = mountain["id"]
    tz = mountain.get("timezone", "Asia/Shanghai")

    ec_source = ec_by_elevation.get(elevation)
    ec_out = _ec_output(elevation, ec_source) if ec_source else {"status": "error", "elevationM": elevation}

    mf_source = mf_by_elevation.get(elevation)
    mf_native = elevation in mountain["mountainForecast"]["elevations"]
    if mf_source:
        mf_out = {
            "status": mf_source["status"],
            "elevationM": elevation,
            "fetchedAt": mf_source.get("fetchedAt"),
            "sourceUrl": mf_source.get("sourceUrl"),
            "forecastUpdatedAt": mf_source.get("forecastUpdatedAt"),
            "periods": mf_source.get("periods", []),
        }
    elif not mf_native:
        mf_out = {"status": "not_available", "elevationM": elevation, "reason": "该来源未发布此海拔"}
    else:
        mf_out = {"status": "error", "elevationM": elevation}

    return {
        "schemaVersion": SCHEMA_VERSION,
        "runId": run_id,
        "generatedAt": generated_at,
        "mountain": {
            "id": mid,
            "name": mountain["name"],
            "nameEn": mountain.get("nameEn"),
            "latitude": mountain["latitude"],
            "longitude": mountain["longitude"],
            "summitElevationM": mountain["summitElevationM"],
            "timezone": tz,
        },
        "elevationM": elevation,
        "sources": {"ecmwf": ec_out, "mountainForecast": mf_out},
    }


def build_site(
    out_dir: Path,
    history_dir: Path,
    raw_dir: Path | None,
    config: dict,
    *,
    now: datetime,
    fetch_ec=fetch_ecmwf,
    fetch_mf=fetch_mountain_forecast,
) -> dict:
    out_dir = Path(out_dir)
    history_dir = Path(history_dir)
    raw_dir = Path(raw_dir) if raw_dir is not None else None

    now_utc = now.astimezone(timezone.utc)
    run_id = now_utc.strftime("%Y%m%dT%H%MZ")
    generated_at = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    prev_snapshot = load_latest_snapshot(history_dir)

    ec_statuses: dict[str, dict] = {}
    mf_statuses: dict[str, dict] = {}
    mountain_index: list[dict] = []
    snapshot_mountains: dict[str, dict] = {}

    for mountain in config["mountains"]:
        mid = mountain["id"]
        prev_sources = _load_previous_sources(prev_snapshot, mid)
        ec_status, ec_by_elevation, ec_raw = _resolve_ec(mountain, prev_sources, fetch_ec)
        mf_status, mf_by_elevation, mf_raw = _resolve_mf(mountain, prev_sources, fetch_mf)
        ec_statuses[mid] = ec_status
        mf_statuses[mid] = mf_status
        if raw_dir is not None:
            _write_raw(raw_dir / run_id, mid, ec_raw, mf_raw)

        tz = mountain.get("timezone", "Asia/Shanghai")
        elevations = sorted(
            set(mountain["ecmwf"]["elevations"]) | set(mountain["mountainForecast"]["elevations"])
        )
        level_payloads: dict[int, dict] = {}
        for elevation in elevations:
            payload = _build_level(
                mountain,
                elevation,
                ec_by_elevation,
                mf_by_elevation,
                run_id,
                generated_at,
            )
            level_payloads[elevation] = payload
            _write_json(
                out_dir / "api" / "v1" / "mountains" / mid / "levels" / f"{elevation}.json",
                payload,
            )

        overview = {
            "schemaVersion": SCHEMA_VERSION,
            "runId": run_id,
            "generatedAt": generated_at,
            "mountain": {
                "id": mid,
                "name": mountain["name"],
                "nameEn": mountain.get("nameEn"),
                "latitude": mountain["latitude"],
                "longitude": mountain["longitude"],
                "summitElevationM": mountain["summitElevationM"],
                "timezone": tz,
            },
            "elevations": [
                {
                    "elevationM": elevation,
                    "ecmwf": level_payloads[elevation]["sources"]["ecmwf"]["status"],
                    "mountainForecast": level_payloads[elevation]["sources"]["mountainForecast"]["status"],
                    "dataUrl": f"api/v1/mountains/{mid}/levels/{elevation}.json",
                }
                for elevation in elevations
            ],
        }
        _write_json(out_dir / "api" / "v1" / "mountains" / f"{mid}.json", overview)

        mountain_index.append(
            {
                "id": mid,
                "name": mountain["name"],
                "nameEn": mountain.get("nameEn"),
                "latitude": mountain["latitude"],
                "longitude": mountain["longitude"],
                "summitElevationM": mountain["summitElevationM"],
                "timezone": tz,
                "elevations": {
                    "ecmwf": mountain["ecmwf"]["elevations"],
                    "mountainForecast": mountain["mountainForecast"]["elevations"],
                },
                "overviewUrl": f"api/v1/mountains/{mid}.json",
            }
        )
        snapshot_mountains[mid] = {
            "levels": {str(elev): payload for elev, payload in level_payloads.items()},
        }

    meta = {
        "schemaVersion": SCHEMA_VERSION,
        "runId": run_id,
        "generatedAt": generated_at,
        "retentionDays": RETENTION_DAYS,
        "sources": {
            "ecmwf": _aggregate(ec_statuses),
            "mountainForecast": _aggregate(mf_statuses),
        },
        "mountains": [mountain["id"] for mountain in config["mountains"]],
        "endpoints": {
            "meta": "api/v1/meta.json",
            "mountains": "api/v1/mountains.json",
            "historyIndex": "api/v1/history/index.json",
        },
    }
    _write_json(out_dir / "api" / "v1" / "meta.json", meta)
    _write_json(
        out_dir / "api" / "v1" / "mountains.json",
        {
            "schemaVersion": SCHEMA_VERSION,
            "runId": run_id,
            "generatedAt": generated_at,
            "mountains": mountain_index,
        },
    )

    snapshot = {
        "schemaVersion": SCHEMA_VERSION,
        "runId": run_id,
        "generatedAt": generated_at,
        "mountains": snapshot_mountains,
    }
    tz_name = config["mountains"][0].get("timezone", "Asia/Shanghai") if config["mountains"] else "Asia/Shanghai"
    now_local = now.astimezone(ZoneInfo(tz_name))
    record_snapshot(history_dir, run_id, now_local.date().isoformat(), snapshot, now_local)
    return meta


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build static forecast API into a directory")
    parser.add_argument("--out", default="dist", help="output directory")
    parser.add_argument("--history-dir", default=None, help="history directory (default: <out>/api/v1/history)")
    parser.add_argument("--raw-dir", default=None, help="directory for raw upstream snapshots")
    parser.add_argument("--config", default=None, help="path to mountains.json")
    parser.add_argument("--now", default=None, help="override current time (ISO 8601)")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    history_dir = Path(args.history_dir) if args.history_dir else out_dir / "api" / "v1" / "history"
    raw_dir = Path(args.raw_dir) if args.raw_dir else None
    now = datetime.fromisoformat(args.now) if args.now else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    config = load_config(args.config)
    meta = build_site(out_dir, history_dir, raw_dir, config, now=now)
    print(json.dumps({"runId": meta["runId"], "sources": meta["sources"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
