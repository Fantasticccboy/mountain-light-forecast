from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

RETENTION_DAYS = 15


def _load_index(history_dir: Path) -> dict:
    path = history_dir / "index.json"
    if not path.exists():
        return {"retentionDays": RETENTION_DAYS, "snapshots": []}
    return json.loads(path.read_text(encoding="utf-8"))


def load_latest_snapshot(history_dir: Path) -> dict | None:
    history_dir = Path(history_dir)
    index = _load_index(history_dir)
    snapshots = sorted(index.get("snapshots", []), key=lambda item: item["runId"], reverse=True)
    for entry in snapshots:
        path = history_dir / f"{entry['runId']}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    return None


def record_snapshot(
    history_dir: Path,
    run_id: str,
    snapshot_date: str,
    payload: dict,
    now_local: datetime,
    retention_days: int = RETENTION_DAYS,
) -> dict:
    history_dir = Path(history_dir)
    history_dir.mkdir(parents=True, exist_ok=True)

    cutoff = now_local.date() - timedelta(days=retention_days - 1)
    index = _load_index(history_dir)
    kept: list[dict] = []

    for entry in index.get("snapshots", []):
        if entry["runId"] == run_id:
            continue
        if date.fromisoformat(entry["date"]) < cutoff:
            old_file = history_dir / f"{entry['runId']}.json"
            if old_file.exists():
                old_file.unlink()
        else:
            kept.append(entry)

    snapshot_path = history_dir / f"{run_id}.json"
    snapshot_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    kept.append({"runId": run_id, "date": snapshot_date, "generatedAt": payload["generatedAt"]})
    kept.sort(key=lambda item: item["runId"], reverse=True)

    new_index = {"retentionDays": retention_days, "snapshots": kept}
    (history_dir / "index.json").write_text(
        json.dumps(new_index, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return new_index
