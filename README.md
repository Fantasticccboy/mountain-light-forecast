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
- 部署：Vercel 导入本仓库，Framework Preset 选 Other，Root Directory 保持仓库根目录；`vercel.json` 已声明 `api/live.py` 与 `includeFiles: src/**`，依赖写在 `pyproject.toml` 的 `[project].dependencies`

## V2 单模型接口（开发中）

V2 以新路径逐步上线，`/api/live` 保持 V1 契约。当前已提供按模型单独抓取的底层接口，适用于模型字段与性能实测：

```text
GET /api/v2/forecast?mountain=meili&model=ecmwf_ifs025&elevation=6740
```

- `mountain`、`model` 必填，`elevation` 默认为该山峰配置的峰顶海拔
- `forecast_days` 可设为 1–10，默认 7；`pressure_levels=false` 可跳过气压层字段
- 当前启用 `ecmwf_ifs`、`ecmwf_ifs025`、`gfs_global`、`icon_global`；AIFS 与 ECMWF ENS 已登记但暂不启用
- 返回 `schema_version: "2.0"`，模型来源、分辨率、采集时间、有效时间、请求与网格坐标、海拔、单位、缺失字段原因和逐小时原始字段
- `model_run_time` 与 `cache_status` 在上游或函数无法可靠确认时返回 `null`，不使用采集时间伪装起报时间
- IFS HRES 9km 不请求气压层字段；当前只对 IFS 0.25° 请求 700/600/500/400/300hPa。GFS 与 ICON 的气压层能力保留为待验证
- 完整的 `/api/v2/live` 多模型聚合以及 `format=full`、`format=ai` 尚未接入
- Vercel 使用统一 WSGI 入口 `app:application`：`/api/live` 与 `/api/v2/forecast` 在同一入口内分发，避免 V2 请求被 V1 handler 接管；`api/live.py` 与 `api/v2/forecast.py` 保留为本地/兼容入口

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
