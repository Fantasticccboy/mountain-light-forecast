from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from mlf.config import load_config  # noqa: E402
from mlf.live import LIVE_CACHE_SECONDS, build_live_payload  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        query = parse_qs(urlparse(self.path).query)
        config = load_config()
        available_mountains = [item["id"] for item in config["mountains"]]

        mountain_id = (query.get("mountain") or [""])[0].strip()
        if not mountain_id:
            self._send(
                400,
                {
                    "error": "missing_mountain",
                    "message": "mountain is required",
                    "availableMountains": available_mountains,
                },
                cache_seconds=0,
            )
            return

        elevation_raw = (query.get("elevation") or [""])[0]
        try:
            elevation = int(elevation_raw)
        except ValueError:
            self._send(
                400,
                {"error": "invalid_elevation", "message": "elevation must be an integer"},
                cache_seconds=0,
            )
            return

        mountain = next((item for item in config["mountains"] if item["id"] == mountain_id), None)
        if mountain is None:
            self._send(
                404,
                {
                    "error": "unknown_mountain",
                    "mountain": mountain_id,
                    "availableMountains": available_mountains,
                },
                cache_seconds=0,
            )
            return

        status, payload = build_live_payload(mountain, elevation)
        cache_seconds = LIVE_CACHE_SECONDS if status == 200 else 0
        self._send(status, payload, cache_seconds=cache_seconds)

    def _send(self, status: int, payload: dict, *, cache_seconds: int) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        if cache_seconds:
            cdn_value = f"s-maxage={cache_seconds}, stale-while-revalidate=300"
            self.send_header("Cache-Control", f"public, {cdn_value}")
            self.send_header("Vercel-CDN-Cache-Control", cdn_value)
            self.send_header("CDN-Cache-Control", cdn_value)
        else:
            self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
