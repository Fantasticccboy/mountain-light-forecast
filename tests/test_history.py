import json
from datetime import datetime
from zoneinfo import ZoneInfo

from mlf.history import RETENTION_DAYS, load_latest_snapshot, record_snapshot

TZ = ZoneInfo("Asia/Shanghai")


def _write(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_record_snapshot_prunes_older_than_15_days(tmp_path):
    _write(tmp_path / "20261203T0000Z.json", {"generatedAt": "old", "runId": "20261203T0000Z"})
    _write(tmp_path / "20261204T0000Z.json", {"generatedAt": "keep", "runId": "20261204T0000Z"})
    _write(
        tmp_path / "index.json",
        {
            "retentionDays": RETENTION_DAYS,
            "snapshots": [
                {"runId": "20261204T0000Z", "date": "2026-12-04", "generatedAt": "keep"},
                {"runId": "20261203T0000Z", "date": "2026-12-03", "generatedAt": "old"},
            ],
        },
    )

    now_local = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
    payload = {"runId": "20261218T0400Z", "generatedAt": "2026-12-18T04:00:00Z"}
    index = record_snapshot(tmp_path, "20261218T0400Z", "2026-12-18", payload, now_local)

    assert not (tmp_path / "20261203T0000Z.json").exists()
    assert (tmp_path / "20261204T0000Z.json").exists()
    assert (tmp_path / "20261218T0400Z.json").exists()
    assert [s["runId"] for s in index["snapshots"]] == ["20261218T0400Z", "20261204T0000Z"]
    assert index["retentionDays"] == 15


def test_load_latest_snapshot_returns_newest(tmp_path):
    now_local = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
    for run_id, date_str in [("20261217T1200Z", "2026-12-17"), ("20261218T0400Z", "2026-12-18")]:
        record_snapshot(
            tmp_path,
            run_id,
            date_str,
            {"runId": run_id, "generatedAt": f"{date_str}T00:00:00Z"},
            now_local,
        )
    latest = load_latest_snapshot(tmp_path)
    assert latest["runId"] == "20261218T0400Z"


def test_load_latest_snapshot_missing_returns_none(tmp_path):
    assert load_latest_snapshot(tmp_path) is None
