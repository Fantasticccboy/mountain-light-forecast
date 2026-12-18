# 固定地理采样点接口设计

状态：用户已批准，2026-12-18

## 意图

在梅里雪山增加可追溯的固定气象采样点，让调用方能分别查看飞来寺观景台、卡瓦格博及山体周边河谷和代表峰位的数据。现有单点 `/api/v2/live` 已完成生产验收，应继续保持原路由和响应结构。

## 目标

- 在山峰配置中登记采样点 ID、名称、坐标、请求海拔、坐标/海拔来源和来源 URL。
- 新增 `/api/v2/samples`，只查询请求中明确列出的采样点。
- 支持模型子集、`format=full`/`format=ai`、预报天数和气压层开关。
- 输出请求点、上游网格点、返回海拔及逐模型重复网格标记。
- 单采样点或单模型失败时保留其他成功结果。
- 限制单次上游请求总数，满足当前 Vercel 10 秒函数时限的验收目标。

## 非目标

- 不改变 `/api/live`、`/api/v2/forecast` 和 `/api/v2/live` 的行为。
- 不在本阶段增加太阳位置、动态日出光路点或 DEM 地形遮挡。
- 不增加 Mountain-Forecast V2、AIFS 或 ENS。
- 不默认请求所有采样点和所有模型。

## 方案与选择

### 方案 A：在 `/api/v2/live` 增加单点 `sample` 参数

每次请求一个采样点，响应结构几乎不变，响应时间和大小容易控制。调用多个点需要多次请求，服务端无法在一次响应内标记不同采样点映射到同一上游网格的情况。

### 方案 B：新增 `/api/v2/samples` 批量查询接口，已选择

显式传入一个或多个采样点，响应以 `data_by_sample` 分组，保留各点与各模型的来源信息，并能在同一请求内标记重复网格。已验收的 `/api/v2/live` 保持不变。此方案增加一个路由和响应结构，需限制采样点数与模型数的组合。

### 方案 C：默认返回所有固定采样点

调用方便，但会将采样点数与模型数相乘，可能造成过大的上游并发、响应体和函数执行时间。此方案不采用。

## 接口草案

```text
GET /api/v2/samples?mountain=meili&samples=feilaisi,kawagebo&format=full
GET /api/v2/samples?mountain=meili&samples=valley&models=ecmwf_ifs025&format=ai&forecast_days=1&pressure_levels=false
```

- `mountain` 必填。
- `samples` 必填，接受逗号分隔的已配置采样点 ID。重复 ID 去重，未知 ID 返回 404。
- `models` 可选，默认使用已启用的四个确定性模型。沿用现有模型错误语义。
- `format` 默认为 `full`，只允许 `full` 和 `ai`。两种格式从同一批上游结果生成。
- `forecast_days` 默认为 7，范围 1–10。
- `pressure_levels` 默认为 true，沿用现有 `false`/`0`/`no` 语义。
- 单次 `采样点数 × 模型数` 不超过 8。超过上限时返回 400 `too_many_requests`，响应给出允许的最大组合数。
- 最大线程数不超过 8。每次上游请求沿用 6 秒超时。是否增加短重试由测试结果决定，不允许重试使执行时间突破函数时限。

成功响应的主体草案如下。

```json
{
  "schema_version": "2.0",
  "mode": "live",
  "status": "ok",
  "format": "full",
  "mountain": {"id": "meili", "name": "梅里雪山"},
  "samples": ["feilaisi", "kawagebo"],
  "data_by_sample": {
    "feilaisi": {
      "sample": {
        "id": "feilaisi",
        "name": "飞来寺观景台",
        "requested_latitude": 28.4412,
        "requested_longitude": 98.87618,
        "requested_elevation_m": 3450,
        "coordinate_source_url": "..."
      },
      "data_by_model": {
        "ecmwf_ifs025": {
          "status": "ok",
          "grid_latitude": 28.5,
          "grid_longitude": 98.875,
          "returned_elevation_m": 3462,
          "grid_key": "ecmwf_ifs025:28.50000:98.87500",
          "grid_duplicate_of": null
        }
      }
    }
  },
  "errors": []
}
```

实际模型结果继续复用现有元数据与 `hourly` 结构。若同一模型在两个请求点返回相同的网格坐标，按请求顺序将后一个点的 `grid_duplicate_of` 设为前一个点 ID。重复网格只做标记，本阶段不复用前一个点的上游响应，因为请求海拔和上游返回海拔可能不同。

若至少一个模型/采样点成功，HTTP 返回 200，整体 `status` 为 `ok` 或 `partial`。全部请求失败时返回 502。仅整体 `status=ok` 的响应缓存 10 分钟，`partial` 和错误响应不缓存。采样接口最多同时发起 4 个上游请求。遇到 429 时最多重试一次，遵循 `Retry-After`。等待时间超出采样请求重试预算时保留该项错误并继续生成部分结果。

## 固定采样点资料候选

所有坐标在配置时存为十进制度。最终配置需要注明 WGS84 或 OSM 来源，海拔附来源与精度说明。

| ID | 候选位置 | 纬度 | 经度 | 海拔候选 | 资料来源 |
|---|---|---:|---:|---:|---|
| `feilaisi` | 飞来寺观景台 | 28.4412 | 98.87618 | 约 3450m | [OSM 地图点](https://mapcarta.com/N3154070663)，海拔见[景点资料](https://gowesternchina.com/attractions/feilai-temple-viewing-platform-meili-snow-mountain) |
| `kawagebo` | 卡瓦格博主峰 | 28.438631 | 98.684911 | 6740m | [Peakbagger，WGS84](https://www.peakbagger.com/peak.aspx?pid=6530) |
| `valley` | 明永河下游河谷候选点 | 28.46 | 98.80 | 约 2245m | [下游河流水样点研究](https://www.mdpi.com/2073-4441/16/7/937) |
| `mountain_north` | Cogar Lapka 峰 | 28.5128 | 98.6065 | 6509m | [OSM 地图点](https://mapcarta.com/N3213727595) |
| `mountain_south` | 缅茨姆峰 | 28.3347 | 98.75 | 6054m | [OSM 地图点](https://mapcarta.com/N3213731835) |

`valley` 的来源点明确描述为明永河下游采样点，海拔约 2245m。它是当前的低谷候选，不在配置说明中称为澜沧江主河道点。坐标核实阶段需要确认点位与澜沧江河谷的关系，若无法确认则保留“明永河下游”名称，并在注释中标明。

## 实施与验收

- 将采样点配置到梅里山峰配置中。暂不为玉龙添加未调研的采样点。
- 抽取公共采集逻辑，避免复制 `/api/v2/live` 的并发、完整格式和 AI 格式处理。
- 增加配置、参数边界、未知点、模型/采样点部分失败、重复网格标记、响应字段、缓存头和 HTTP 路由测试。
- 先对每个采样点分别发真实单模型请求，检查坐标、海拔和有效时间。随后验收 2 点 × 4 模型的最大组合。
- 线上记录 HTTP 状态、各点/模型耗时、响应字节、缓存 MISS/HIT、请求与上游网格坐标、数组长度和缺失字段原因。
- 验证 V1 与 `/api/v2/live` 生产行为保持不变。

## 审批决定

用户已批准方案 B、响应结构、`valley` 使用“明永河下游”显示名，以及每次最多 8 组模型×采样点请求。
