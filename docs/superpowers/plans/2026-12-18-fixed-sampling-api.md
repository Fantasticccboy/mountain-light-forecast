# 固定地理采样点接口实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增 `/api/v2/samples`，支持梅里雪山固定采样点的并发逐模型预报查询，并保留已有接口契约。

**Architecture:** 在 `config/mountains.json` 添加有来源说明的梅里采样点。`src/mlf/api_routes.py` 复用现有模型抓取与 AI 精简处理，按采样点和模型组合并发抓取，按请求顺序整理响应并标记相同模型网格。`app.py` 将新路由接入统一 WSGI 应用。

**Tech Stack:** Python 3.11+, pytest, requests, Vercel WSGI。

**Spec:** `docs/superpowers/specs/2026-12-18-fixed-sampling-design.md`

## Global Constraints

- 保留 `/api/live`、`/api/v2/live` 和 `/api/v2/forecast` 行为。
- 单次采样点数×模型数最多为 8，最大线程数为 8。
- `forecast_days` 范围为 1–10，默认 7。
- `format` 只允许 `full` 和 `ai`，默认 `full`。
- 成功结果缓存 600 秒，失败结果不缓存。
- 只使用真实坐标来源，不生成或伪造天气数据。

## Review Focus

- 请求组合数超过 8 时，必须在上游请求前返回 400。
- 一个或多个上游请求失败时，必须保留同一批次中成功的数据。
- 重复网格按模型分别标记，并保持输入采样点顺序。
- `ai` 响应要保留每个成功模型完整的时间轴。
- 对未配置采样点、未启用模型和无成功结果的请求返回稳定错误状态。

---

### Task 1: 固定采样点配置

**Files:**
- Modify: `config/mountains.json`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `meili.samples`, each with `id`, `name`, `latitude`, `longitude`, `elevationM`, and provenance fields.

- [x] **Step 1: Write a failing configuration test**
  - Assert the five approved sample IDs, coordinates, elevations, and coordinate/altitude source fields are present under `meili.samples`.
- [x] **Step 2: Run the targeted test and confirm it fails because samples are absent**
  - Run: `pytest tests/test_config.py -q`
- [x] **Step 3: Add the approved sample records**
  - Use the five points and sources recorded in the design spec. Label `valley` as `明永河下游河谷候选点`.
- [x] **Step 4: Run the targeted test and confirm it passes**
  - Run: `pytest tests/test_config.py -q`

### Task 2: Samples route validation and aggregation

**Files:**
- Modify: `src/mlf/api_routes.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `meili.samples` from Task 1, `_fetch_v2_model`, `_ai_model_view`, and `fetch_model_forecast`.
- Produces: `v2_samples_response(query_string: str) -> tuple[int, dict[str, str], bytes]`.

- [x] **Step 1: Add failing tests for `/api/v2/samples` route and validation**
  - Cover missing `samples`, unknown sample, unknown/disabled model, invalid format/day range, and request product above 8.
- [x] **Step 2: Run those tests and confirm they fail because the route does not exist**
  - Run: `pytest tests/test_app.py -q`.
- [x] **Step 3: Add route validation and bounded concurrent model fetches**
  - Parse and deduplicate comma-separated sample IDs and model IDs, preserve request order, and reject requests with more than 8 sample/model pairs before fetching.
  - Reuse existing model fetching behavior with each sample's requested coordinates/elevation.
  - Return `data_by_sample`, `data_by_model`, partial-success metadata, and per-model grid duplicate markers.
  - Keep cached success at 600 seconds and disable caching for errors.
- [x] **Step 4: Add failing tests for full/AI payloads, partial/all failures, grid duplicates, and cache behavior**
- [x] **Step 5: Run targeted tests, confirm expected failures, implement the minimal behavior, and verify them green**
  - Run: `pytest tests/test_app.py -q`.

### Task 3: WSGI route registration and regression verification

**Files:**
- Modify: `app.py`
- Test: `tests/test_app.py`, `tests/test_vercel_config.py`

**Interfaces:**
- Consumes: `v2_samples_response` from Task 2.
- Produces: `/api/v2/samples` in the unified WSGI `ROUTES` mapping.

- [x] **Step 1: Add a failing WSGI routing test for `/api/v2/samples`**
- [x] **Step 2: Run it and confirm it returns `not_found`**
- [x] **Step 3: Register the new route and update path/config expectations if needed**
- [x] **Step 4: Run targeted routing tests and confirm the new route passes**
  - Run: `pytest tests/test_app.py tests/test_vercel_config.py -q`.
- [x] **Step 5: Run the complete test suite**
  - Run: `pytest -q`.
- [x] **Step 6: Perform a separate final diff and regression review**
  - Confirm V1, `/api/v2/live`, and `/api/v2/forecast` code paths and contracts are unchanged.
  - Record verification and any ruling in the execution ledger.

