# 山光预报 · mountain-light-forecast

玉龙雪山、梅里雪山的 ECMWF 与 Mountain-Forecast 原始预报数据接口。

- 数据来源：ECMWF（经 Open-Meteo `ecmwf_ifs025`）与 Mountain-Forecast.com
- 第一期范围：只转发两源原始数据，不计算日照金山 / 月照银山指数等派生指标
- 静态接口：每天北京时间 08:00、20:00 由 GitHub Actions 生成并部署到 GitHub Pages
- 实时接口：Vercel Python Serverless 按需抓取两源，边缘缓存 10 分钟
- 历史保留：15 个自然日

## 山峰

| id | 名称 | 坐标 | 峰顶 | EC 海拔（m） | Mountains 原生海拔（m） |
|---|---|---|---|---|---|
| `jade-dragon` | 玉龙雪山 | 27.10, 100.18 | 5596m | 2000–5500 每 500m + 5596 | 2000 / 3000 / 4000 / 5000 / 5596 |
| `meili` | 梅里雪山（卡瓦格博） | 28.438, 98.683 | 6740m | 2000–6500 每 500m + 6740 | 2000 / 3000 / 4000 / 5000 / 6000 / 6740 |

Mountains 只提供原生海拔，不插值；EC 有而 Mountains 没有的海拔，`mountainForecast.status` 为 `not_available`。

## 静态接口（GitHub Pages）

根地址：`https://fantasticccboy.github.io/mountain-light-forecast/`

| 路径 | 说明 |
|---|---|
| `api/v1/meta.json` | 运行时间、runId、各来源状态、保留天数 |
| `api/v1/mountains.json` | 山峰索引 |
| `api/v1/mountains/{id}.json` | 山峰概览、各海拔来源状态与数据地址 |
| `api/v1/mountains/{id}/levels/{elevation}.json` | 指定海拔的两源原始数据（EC 逐小时 + Mountains 分段） |
| `api/v1/history/index.json` | 历史快照索引 |
| `api/v1/history/{runId}.json` | 指定 runId 的完整快照 |

示例：

```text
https://fantasticccboy.github.io/mountain-light-forecast/api/v1/mountains/meili/levels/6000.json
```

## 实时接口（Vercel Serverless）

```text
GET https://mountain-light-forecast.vercel.app/api/live?mountain=meili&elevation=6000
```

- `mountain` 与 `elevation` 均必填，无默认值
- 返回两源原始数据（`mode: "live"`），不含指数等派生指标
- 边缘缓存 10 分钟：`Cache-Control: public, s-maxage=600, stale-while-revalidate=300`
- 错误：缺少 `mountain` → 400 `missing_mountain`；缺少/非整数 `elevation` → 400 `invalid_elevation`；未知山峰 → 404 `unknown_mountain`；未知海拔 → 404 `unknown_elevation`；两源都失败 → 502 `upstream_unavailable`
- 部署：Vercel 导入本仓库，Framework Preset 选 Other，Root Directory 保持仓库根目录；`vercel.json` 配置统一入口 `app.py`，依赖写在 `pyproject.toml` 的 `[project].dependencies`

## V2 单模型接口

V2 使用独立路径，`/api/live` 保持 V1 契约。单模型接口和多模型接口均已完成生产验收：

```text
GET /api/v2/forecast?mountain=meili&model=ecmwf_ifs025&elevation=6740
```

- `mountain`、`model` 必填，`elevation` 默认为该山峰配置的峰顶海拔
- `forecast_days` 可设为 1–10，默认 7；`pressure_levels=false` 可跳过气压层字段
- 当前启用 `ecmwf_ifs`、`ecmwf_ifs025`、`gfs_global`、`icon_global`；AIFS 与 ECMWF ENS 已登记但暂不启用
- 返回 `schema_version: "2.0"`，模型来源、分辨率、采集时间、有效时间、请求与网格坐标、海拔、单位、缺失字段原因和逐小时原始字段
- `model_run_time` 与 `cache_status` 在上游或函数无法可靠确认时返回 `null`，不使用采集时间伪装起报时间
- IFS HRES 9km 不请求气压层字段；当前只对 IFS 0.25° 请求 700/600/500/400/300hPa。GFS 与 ICON 的气压层能力保留为待验证
## V2 多模型接口

`/api/v2/live` 并发读取已启用的确定性模型，并对单模型失败做隔离：

```text
GET /api/v2/live?mountain=meili&format=full
GET /api/v2/live?mountain=meili&format=ai&models=ecmwf_ifs,ecmwf_ifs025
```

- 默认抓取当前已启用的 IFS HRES、IFS 0.25°、GFS Global 与 ICON Global；`models` 可用逗号指定子集，每次最多 4 个
- `format` 默认为 `full`，可选 `ai`。一次请求只采集一次上游数据，再按所选格式组织响应
- `full` 保留每个模型返回的完整逐小时数据；`ai` 保留完整有效时间序列及精选云量、温度、降水、风、辐射与 700/500hPa 字段，并列出为精简格式省略的字段
- 单模型失败时其他模型数据仍返回，整体 `status` 为 `partial`；全部失败返回 502
- 支持 `elevation`、`forecast_days`、`pressure_levels`，缓存 10 分钟
- Vercel 使用统一 WSGI 入口 `app:application`：`/api/live`、`/api/v2/forecast`、`/api/v2/live`、`/api/v2/samples` 与 `/api/v2/mountain-forecast` 在同一入口内分发，避免 V2 请求被 V1 handler 接管；`api/` 下 handler 保留为本地/兼容入口

## V2 固定采样点接口

`/api/v2/samples` 按采样点与模型批量请求梅里雪山预报：

```text
GET /api/v2/samples?mountain=meili&samples=feilaisi,kawagebo&format=full
GET /api/v2/samples?mountain=meili&samples=valley&models=ecmwf_ifs025&format=ai&forecast_days=1
```

- `samples` 为必填逗号分隔 ID，支持 `feilaisi`、`kawagebo`、`valley`、`mountain_north`、`mountain_south`；重复 ID 会去重
- 默认使用已启用的四个确定性模型，`models` 可用于指定子集；每次采样点数×模型数最多为 8
- `format` 支持 `full` 和 `ai`，默认 `full`；`forecast_days` 为 1–10，默认 7；`pressure_levels=false` 可关闭气压层
- 响应在 `data_by_sample` 下再按 `data_by_model` 分组，包含坐标/海拔来源、实际网格、返回海拔和逐模型重复网格标记
- 上游并发上限为 4；遇到 429 最多按 `Retry-After` 重试一次，等待时间超出重试预算时保留错误
- 单项上游失败会返回部分成功数据和错误清单；全部失败返回 502；仅完整成功响应缓存 10 分钟
- `valley` 当前代表明永河下游候选点，来源资料未确认其位于澜沧江主河道

## V2 Mountain-Forecast 专业山地预报接口

`/api/v2/mountain-forecast` 按山峰和已配置海拔读取 Mountain-Forecast 的山地预报：

```text
GET /api/v2/mountain-forecast?mountain=meili&elevation=6740
GET /api/v2/mountain-forecast?mountain=jade-dragon&elevation=5000
```

- `mountain` 必填，`elevation` 默认该山峰的峰顶海拔，必须是 Mountain-Forecast 已配置的海拔档位
- 响应为 `schema_version: "2.0"`，包含 Mountain-Forecast 来源 URL、抓取时间、海拔、预报时段及数值字段单位
- `data.periods` 保留来源的 AM/PM/night 预报粒度，不会伪装成逐小时数据；字段名使用 snake_case
- 上游成功结果缓存 10 分钟；参数错误不请求上游，上游错误返回 502 且不缓存
- 此接口独立于 `/api/v2/live` 和 `/api/v2/samples` 的逐小时模型结果，避免混淆不同数据来源和时间粒度

## 开发

```bash
pip install -r requirements.txt
python -m pytest -q
PYTHONPATH=src python -m mlf.build --out build/preview --raw-dir build/raw
```

## 运维注意

- GitHub 定时任务可能延迟几分钟到几十分钟；公开仓库连续 60 天无提交会被暂停定时任务
- 若推送 `gh-pages` 报 403，到仓库 Settings → Actions → General → Workflow permissions 开启 Read and write permissions
- 原始上游响应作为 Actions artifact 保留 15 天（`raw-<run_id>`）
- 预报数据仅供参考，山地活动请以官方气象预警为准

## 计划与进度

- [V2 现状与后续路线](docs/plans/2026-12-18-v2-roadmap.md)
- [V1 第一期实施计划与验收记录](docs/plans/2026-12-18-phase1-api.md)
