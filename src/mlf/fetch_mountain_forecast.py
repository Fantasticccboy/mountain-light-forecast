from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup

PERIOD_HOURS = {"AM": 8, "PM": 14, "night": 20}
TEXT_ROWS = (
    "phrases",
    "cloud-base",
    "wind",
    "snow",
    "rain",
    "temperature-max",
    "temperature-min",
    "temperature-chill",
    "freezing-level",
    "sunrise",
    "sunset",
)

BASE_URL = "https://www.mountain-forecast.com/peaks/{slug}/forecasts/{elevation}"
USER_AGENT = (
    "Mozilla/5.0 (compatible; mountain-light-forecast/0.1; "
    "+https://github.com/Fantasticccboy/mountain-light-forecast)"
)


class FetchError(RuntimeError):
    pass


def _number(text: str):
    text = (text or "").strip()
    if text in {"", "—", "-", "–", "N/A"}:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    value = float(match.group())
    return int(value) if value.is_integer() else value


def _clock(text: str):
    text = (text or "").strip()
    return text if re.fullmatch(r"\d{1,2}:\d{2}", text) else None


def _forecast_date(date_attr: str, label: str) -> str:
    parsed = date.fromisoformat(date_attr)
    day_match = re.search(r"\b(\d{1,2})\b", label or "")
    if day_match:
        displayed_day = int(day_match.group(1))
        for offset in (-1, 0, 1):
            candidate = parsed + timedelta(days=offset)
            if candidate.day == displayed_day:
                return candidate.isoformat()
    # Mountain-Forecast's date attribute can point to the preceding UTC day
    # when the rendered forecast day label is unavailable.
    return (parsed + timedelta(days=1)).isoformat()


def _parse_wind(text: str):
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*([A-Z]+)?", text or "")
    if not match:
        return None, None
    return _number(match.group(1)), match.group(2)


def parse_forecast_html(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table.forecast-table__table--content")
    if table is None:
        raise ValueError("forecast table not found")

    rows = {
        tr.get("data-row"): tr
        for tr in table.select("tr.forecast-table__row")
        if tr.get("data-row")
    }
    if "days" not in rows or "phrases" not in rows:
        raise ValueError("required forecast rows missing")

    day_cells = rows["days"].find_all("td", recursive=False)
    days = [
        _forecast_date(td.get("data-date"), td.get_text(" ", strip=True))
        for td in day_cells
        if td.get("data-date")
    ]
    if not days:
        raise ValueError("no forecast days found")
    first_forecast_day = date.fromisoformat(days[0])

    columns = {}
    for name in TEXT_ROWS:
        row = rows.get(name)
        if row is None:
            columns[name] = [""] * (len(days) * 3)
        else:
            columns[name] = [
                " ".join(td.get_text(" ", strip=True).split())
                for td in row.find_all("td", recursive=False)
            ]

    time_row = rows.get("time")
    time_cells = time_row.find_all("td", recursive=False) if time_row is not None else []
    if not time_cells:
        raise ValueError("forecast time row missing")
    period_labels = [" ".join(td.get_text(" ", strip=True).split()) for td in time_cells]
    unknown_periods = [label for label in period_labels if label not in PERIOD_HOURS]
    if unknown_periods:
        raise ValueError(f"unknown forecast periods: {unknown_periods}")

    periods: list[dict] = []
    for i, period in enumerate(period_labels):

        def text(name: str) -> str:
            values = columns[name]
            return values[i] if i < len(values) else ""

        wind_speed, wind_direction = _parse_wind(text("wind"))
        periods.append(
            {
                "date": (first_forecast_day + timedelta(days=i // 3)).isoformat(),
                "period": period,
                "hourLocal": PERIOD_HOURS[period],
                "phrase": text("phrases") or None,
                "cloudBaseM": _number(text("cloud-base")),
                "windSpeedKmh": wind_speed,
                "windDirection": wind_direction,
                "snowCm": _number(text("snow")),
                "rainMm": _number(text("rain")),
                "tempMaxC": _number(text("temperature-max")),
                "tempMinC": _number(text("temperature-min")),
                "tempChillC": _number(text("temperature-chill")),
                "freezingLevelM": _number(text("freezing-level")),
                "sunriseLocal": _clock(text("sunrise")),
                "sunsetLocal": _clock(text("sunset")),
            }
        )
    return periods


def fetch_mountain_forecast(
    mountain: dict,
    session: requests.Session | None = None,
    timeout: int = 30,
) -> dict:
    http = session or requests.Session()
    slug = mountain["mountainForecast"]["slug"]
    by_elevation: dict[str, dict] = {}
    raw: dict[str, str] = {}

    for elevation in mountain["mountainForecast"]["elevations"]:
        url = BASE_URL.format(slug=slug, elevation=elevation)
        try:
            response = http.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            if response.status_code != 200:
                raise FetchError(f"HTTP {response.status_code} for {url}")
            periods = parse_forecast_html(response.text)
        except FetchError:
            raise
        except (requests.RequestException, ValueError) as exc:
            raise FetchError(f"Mountain-Forecast failed at {elevation}m: {exc}") from exc
        by_elevation[str(elevation)] = {"sourceUrl": url, "periods": periods}
        raw[str(elevation)] = response.text

    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"fetchedAt": fetched_at, "byElevation": by_elevation, "raw": raw}
