"""Shared JSON response builder for Vercel handlers and the WSGI entrypoint."""

from __future__ import annotations

import json
from typing import Any


def build_json_response(
    status: int,
    payload: dict[str, Any],
    *,
    cache_seconds: int = 0,
) -> tuple[int, dict[str, str], bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Access-Control-Allow-Origin": "*",
        "Content-Length": str(len(body)),
    }
    if cache_seconds:
        cdn_value = f"s-maxage={cache_seconds}, stale-while-revalidate=300"
        headers["Cache-Control"] = f"public, {cdn_value}"
        headers["Vercel-CDN-Cache-Control"] = cdn_value
        headers["CDN-Cache-Control"] = cdn_value
    else:
        headers["Cache-Control"] = "no-store"
    return status, headers, body
