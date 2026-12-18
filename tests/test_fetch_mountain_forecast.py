import pytest

from mlf.fetch_mountain_forecast import FetchError, fetch_mountain_forecast, parse_forecast_html

MINIMAL_HTML = """
<table class="forecast-table__table forecast-table__table--content groups-6">
  <tr class="forecast-table__row" data-row="days">
    <th></th><td data-date="2026-12-18">Saturday 19</td>
  </tr>
  <tr class="forecast-table__row" data-row="time">
    <th></th><td data-hour="20">night</td><td data-hour="8">AM</td><td data-hour="14">PM</td>
  </tr>
  <tr class="forecast-table__row" data-row="phrases">
    <th></th><td>clear</td><td>some clouds</td><td>cloudy</td>
  </tr>
  <tr class="forecast-table__row" data-row="cloud-base">
    <th>Cloud base ( m )</th><td>5400</td><td>—</td><td>—</td>
  </tr>
  <tr class="forecast-table__row" data-row="wind">
    <th>km/h</th><td>90 WSW</td><td>80 W</td><td>60 NW</td>
  </tr>
  <tr class="forecast-table__row" data-row="snow">
    <th>cm</th><td>—</td><td>—</td><td>2</td>
  </tr>
  <tr class="forecast-table__row" data-row="rain">
    <th>mm</th><td>—</td><td>0.5</td><td>—</td>
  </tr>
  <tr class="forecast-table__row" data-row="temperature-max">
    <th>max ° C</th><td>-17</td><td>-14</td><td>-14</td>
  </tr>
  <tr class="forecast-table__row" data-row="temperature-min">
    <th>min ° C</th><td>-18</td><td>-15</td><td>-15</td>
  </tr>
  <tr class="forecast-table__row" data-row="temperature-chill">
    <th>chill ° C</th><td>-36</td><td>-32</td><td>-31</td>
  </tr>
  <tr class="forecast-table__row" data-row="freezing-level">
    <th>Freezing level m</th><td>3250</td><td>3700</td><td>2800</td>
  </tr>
  <tr class="forecast-table__row" data-row="sunrise">
    <th></th><td>—</td><td>8:02</td><td>—</td>
  </tr>
  <tr class="forecast-table__row" data-row="sunset">
    <th></th><td>—</td><td>—</td><td>6:28</td>
  </tr>
</table>
"""

MOUNTAIN = {
    "id": "jade-dragon",
    "mountainForecast": {
        "slug": "Jade-Dragon-Snow-Mountain",
        "elevations": [2000, 5000],
    },
}


class FakeResponse:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code


class FakeSession:
    def __init__(self, responses):
        self.responses = responses
        self.urls = []

    def get(self, url, headers=None, timeout=None):
        self.urls.append(url)
        return self.responses[url]


def test_parse_forecast_html_extracts_periods():
    periods = parse_forecast_html(MINIMAL_HTML)
    assert len(periods) == 3
    night, am, pm = periods

    assert night["date"] == "2026-12-19"
    assert night["period"] == "night"
    assert night["hourLocal"] == 20
    assert night["tempMinC"] == -18
    assert am["date"] == "2026-12-19"
    assert am["period"] == "AM"
    assert am["hourLocal"] == 8
    assert am["phrase"] == "some clouds"
    assert am["cloudBaseM"] is None
    assert am["windSpeedKmh"] == 80
    assert am["windDirection"] == "W"
    assert am["snowCm"] is None
    assert am["rainMm"] == 0.5
    assert am["tempMaxC"] == -14
    assert am["tempMinC"] == -15
    assert am["tempChillC"] == -32
    assert am["freezingLevelM"] == 3700
    assert am["sunriseLocal"] == "8:02"
    assert am["sunsetLocal"] is None

    assert pm["phrase"] == "cloudy"
    assert pm["rainMm"] is None
    assert pm["sunsetLocal"] == "6:28"
    assert pm["hourLocal"] == 14
    assert pm["snowCm"] == 2


def test_parse_forecast_html_uses_local_day_when_source_date_label_is_missing():
    html = MINIMAL_HTML.replace("Saturday 19", "")

    periods = parse_forecast_html(html)

    assert periods[0]["date"] == "2026-12-19"


def test_parse_forecast_html_advances_dates_for_each_three_period_group():
    html = MINIMAL_HTML.replace(
        '<td data-date="2026-12-18">Saturday 19</td>',
        '<td data-date="2026-12-18">Saturday 19</td><td data-date="2026-12-18"></td>',
    ).replace(
        '<td data-hour="14">PM</td>\n  </tr>\n  <tr class="forecast-table__row" data-row="phrases">',
        '<td data-hour="14">PM</td><td data-hour="20">night</td><td data-hour="8">AM</td>'
        '<td data-hour="14">PM</td>\n  </tr>\n  <tr class="forecast-table__row" data-row="phrases">',
    )

    periods = parse_forecast_html(html)

    assert periods[1]["date"] == "2026-12-19"
    assert periods[4]["date"] == "2026-12-20"


def test_parse_forecast_html_requires_table():
    with pytest.raises(ValueError, match="forecast table not found"):
        parse_forecast_html("<html><body>blocked</body></html>")


def test_fetch_mountain_forecast_per_elevation():
    base = "https://www.mountain-forecast.com/peaks/Jade-Dragon-Snow-Mountain/forecasts/"
    session = FakeSession(
        {
            base + "2000": FakeResponse(MINIMAL_HTML),
            base + "5000": FakeResponse(MINIMAL_HTML),
        }
    )
    result = fetch_mountain_forecast(MOUNTAIN, session=session)
    assert set(result["byElevation"]) == {"2000", "5000"}
    assert result["byElevation"]["5000"]["sourceUrl"] == base + "5000"
    assert len(result["byElevation"]["5000"]["periods"]) == 3
    assert result["byElevation"]["5000"]["periods"][0]["phrase"] == "clear"
    assert set(result["raw"]) == {"2000", "5000"}
    assert session.urls == [base + "2000", base + "5000"]


def test_fetch_mountain_forecast_raises_on_404():
    base = "https://www.mountain-forecast.com/peaks/Jade-Dragon-Snow-Mountain/forecasts/"
    session = FakeSession({base + "2000": FakeResponse("not found", status_code=404)})
    mountain = {"id": "x", "mountainForecast": {"slug": "Jade-Dragon-Snow-Mountain", "elevations": [2000]}}
    with pytest.raises(FetchError, match="HTTP 404"):
        fetch_mountain_forecast(mountain, session=session)
