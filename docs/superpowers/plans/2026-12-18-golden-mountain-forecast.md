# 日照金山定性预测实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为梅里飞来寺观景点至卡瓦格博主峰提供有太阳几何、地形遮挡和逐小时天气依据的日照金山定性预测。

**Architecture:** 保持现有 V1/V2 原始天气接口契约不变。在 `src/mlf` 增加太阳位置、地形视线和综合判定模块，由新的 `/api/v2/illumination` 路由组合配置、离线准备的 DEM 衍生数据、V2 逐小时模型天气和现有 Mountain-Forecast 分海拔预报。Mountain-Forecast 当前已由旧版 `/api/live` 使用，先规范化其 AM/PM/night 时段及元数据，再作为独立来源纳入新接口。仅支持已配置的 `meili`、`feilaisi`、`kawagebo` 组合。云端 MCP 报告工具在 API 稳定后调用该接口，继续通过现有天气接口提供原始天气明细。

**Tech Stack:** Python 3.11+, pytest, 当前 WSGI/Vercel 应用与现有天气模型采集代码。DEM 处理工具和太阳位置算法依赖在数据验证任务后选定，避免在确认覆盖、许可证和部署体积前引入不必要的 GIS 依赖。

**Spec:** `docs/superpowers/specs/2026-12-18-golden-mountain-forecast-design.md`

## 全局约束

- 不改变 `/api/live`、`/api/v2/live`、`/api/v2/forecast` 和 `/api/v2/samples` 的既有响应契约。
- 首版只接受 `mountain=meili`、`viewpoint=feilaisi`、`target=kawagebo`。尚未配置的组合返回稳定参数错误。
- 所有时间以 `Asia/Shanghai` 展示和筛选，只把当前时刻之后的时段描述为未来机会。
- 太阳几何与地形几何、天气预报分项返回，不能把模型云量或 DEM 推导包装成确定观测事实。
- 无历史实测校准前只返回定性状态，不输出命中概率或暗示统计置信度的分数。
- DEM 衍生文件必须记录来源、版本、空间分辨率、处理参数和所需归属声明。在线请求不得下载或处理整幅 DEM。
- 部分模型失败时保留成功模型的结果，明确报告状态和缺失数据。
- 保持模型×采样点请求上限和现有并发保护，避免新接口扩大上游请求压力。

## Review Focus

- 日期、时区、闰日和跨日边界的太阳方位、高度及日出时刻计算准确且可复现。
- 地形地平线采用真实目标区域数据并正确处理方位角环绕、无数据区和低太阳高度角。
- 判断目标峰面受光时，算法确实覆盖太阳光线至目标峰的地形遮挡和目标面方向，不能仅凭当地日出时间推断。
- 飞来寺观景视线与卡瓦格博受光状态分开表达，避免混为一个布尔值。
- DEM 覆盖、DSM/DTM 差异、许可证、归属和 Vercel 包体积得到验证并写入数据说明。
- 未来窗口筛选、数据不足和部分成功行为有自动化测试。
- MCP 对新接口的解释遵循结构化字段，不擅自生成概率或补齐缺失值。

---

### Task 1: 验证 DEM 数据与部署方案

**Files:**
- Create: `data/terrain/meili/README.md` 或经验证后确定的等效数据说明文件
- Create: `scripts/terrain/` 下的 DEM 准备脚本（仅在确认可自动复现后）
- Test: `tests/test_terrain_data.py`

**Interfaces:**
- Produces: 可复现的梅里观景点—卡瓦格博区域地形输入或精简地平线衍生文件，以及数据来源元数据。

- [ ] 确认候选 DEM 在观景点、目标峰和目标峰周边均有覆盖，记录版本、分辨率、坐标参考系、垂直基准、DSM/DTM 属性和许可归属要求。
- [ ] 比较原始 DEM 文件体积与 Vercel 函数包限制，确定生成阶段离线执行，运行期只读取紧凑衍生数据。
- [ ] 选定最小可验证数据表达，至少能查询飞来寺至峰顶观测视线和太阳方位对应的地形遮挡。若 DEM 或目标峰顶定位不足以支撑结论，应在输出中将对应状态设为数据不足。
- [ ] 编写数据元信息校验测试，覆盖缺文件、来源字段缺失、坐标范围错误和不兼容版本。
- [ ] 运行：`pytest tests/test_terrain_data.py -q`，确认数据资源检查可在 CI 环境中执行。
- [ ] 记录下载/生成命令、归属文本和人工检查步骤，禁止把不可再分发的数据直接提交仓库。

### Task 2: 太阳位置与日出事件模块

**Files:**
- Create: `src/mlf/solar.py`
- Test: `tests/test_solar.py`
- Modify: `pyproject.toml` 或 `requirements.txt`（仅当选定实现需要新依赖）

**Interfaces:**
- Consumes: 经纬度、高程、日期时间和 IANA 时区。
- Produces: 带时区的日出/日落事件以及逐时太阳方位角、高度角和太阳在地平线下状态。

- [ ] 先添加已知坐标和日期的参考值测试，覆盖梅里坐标、北京时间、闰日、跨 UTC/本地日期、日出日落边界和无日出/无日落情况。
- [ ] 运行：`pytest tests/test_solar.py -q`，确认测试因模块缺失失败。
- [ ] 比较轻量算法与经维护的太阳位置实现，记录精度、许可和依赖体积后选定方案。
- [ ] 实现纯计算函数，输入输出显式使用 timezone-aware `datetime` 和度数单位，避免与天气数组的字符串时间隐式混用。
- [ ] 为方位角规范化、夏令时规则（由时区数据库处理）和太阳低于地平线的输出定义稳定行为。
- [ ] 运行：`pytest tests/test_solar.py -q`，再运行：`pytest tests/test_v2_api.py -q`。

### Task 3: 地形视线与目标峰受光计算

**Files:**
- Create: `src/mlf/terrain.py`
- Test: `tests/test_terrain.py`
- Create: `data/terrain/meili/` 下经 Task 1 验证的紧凑衍生数据（如适合纳入部署）

**Interfaces:**
- Consumes: 太阳方位/高度、观景点位置、目标峰位置与高程、目标面方向和衍生地形数据。
- Produces: 观景点到目标峰的可见性状态、目标峰面直射受光状态、遮挡原因及使用的数据版本。

- [ ] 添加合成地形剖面测试，覆盖无遮挡、山脊遮挡、观测点高程、目标峰顶和缺测地形。
- [ ] 添加太阳光线到目标点的遮挡测试，覆盖太阳方位角 0/360 度边界和低高度角。
- [ ] 运行：`pytest tests/test_terrain.py -q`，确认未实现时失败。
- [ ] 实现可测试的视线插值和遮挡判定函数，分开计算“观景点能否看到峰体”和“峰面是否被太阳直射”。
- [ ] 通过地形剖面或目标面法向表达受光条件，明确结果空间含义与 DEM 分辨率限制。
- [ ] 对超出数据覆盖、无效高程、峰顶定位不可靠和超出算法精度范围的情况返回 `unknown`/数据不足原因，不做外推。
- [ ] 运行：`pytest tests/test_terrain.py -q`。

### Task 4: Mountain-Forecast 专业山地预报规范化

**Files:**
- Modify: `src/mlf/fetch_mountain_forecast.py`
- Modify: `src/mlf/live.py`（仅在共享解析或共用来源组装逻辑需要时，保持 V1 响应兼容）
- Test: `tests/test_fetch_mountain_forecast.py`
- Test: `tests/test_live.py`

**Interfaces:**
- Consumes: Mountain-Forecast 页面解析出的分海拔 AM/PM/night 预报。
- Produces: `/api/v2/mountain-forecast` 来源专用接口，按单个已配置海拔返回标准化山地预报记录，包含来源 URL、抓取时间、海拔、预报日期、当地时段和字段单位/缺失原因。

- [ ] 盘点当前抓取器与配置中的梅里、卡瓦格博和玉龙海拔档位，确认飞来寺/卡瓦格博本次预测需要请求的档位及其适用性。
- [ ] 使用固定 HTML 样本为日期、AM/PM/night、云底、风、降雪/降雨、温度、风寒、冰冻层、日出日落解析补充回归测试。
- [ ] 运行：`pytest tests/test_fetch_mountain_forecast.py tests/test_live.py -q`，确认新增的日期/时段/元数据测试失败。
- [ ] 将可复用的标准化解析结果独立于 V1 HTTP 响应组装，保留现有 `/api/live` 字段和行为。
- [ ] 明确 AM/PM/night 是较粗粒度预报时段，不插值成小时值；缺少时段或海拔时返回明确的缺失原因。
- [ ] 为超时、HTTP 错误、HTML 结构变更、部分海拔成功和来源 URL/抓取时间编写测试。
- [ ] 运行：`pytest tests/test_fetch_mountain_forecast.py tests/test_live.py -q`，并确认 V1 兼容测试通过。
- [ ] 为 V2 路由补充必填/未知山峰、非整数/未配置海拔、上游错误、V2 元数据、snake_case 字段和不缓存失败的契约测试。
- [ ] 验证：`pytest tests/test_app.py tests/test_live.py tests/test_fetch_mountain_forecast.py tests/test_vercel_config.py -q`，随后完成生产真实请求验收。

### Task 5: 定性天气融合与未来时段筛选

**Files:**
- Create: `src/mlf/illumination.py`
- Test: `tests/test_illumination.py`
- Modify: `config/mountains.json`（仅在需要补充经过核实的观景方向、目标峰面或地形参数时）

**Interfaces:**
- Consumes: 太阳事件、地形状态、`/api/v2/samples` 的飞来寺和卡瓦格博逐小时天气结果，以及规范化的 Mountain-Forecast 分海拔时段预报。
- Produces: 按未来有效时段排列的结构化定性判断、判断依据、各来源数据和不确定性。

- [ ] 为清晨时段、过去的时段、逐小时字段缺失、模型间云量分歧、Mountain-Forecast 粗时段与逐小时结果不一致、降水和能见度缺失编写测试。
- [ ] 定义透明规则，将太阳可见窗口、目标受光、观景视线、V2 低云/总云与降水、Mountain-Forecast 云底/降水/风雪等条件组合为“条件较有利、条件一般、遮挡风险较高、数据不足”。
- [ ] 运行：`pytest tests/test_illumination.py -q`，确认测试先失败。
- [ ] 实现可解释规则，每个标签均附对应因素和未采用的缺失字段；模型间分歧、V2 模型与 Mountain-Forecast 的差异分别返回，不把来源之间的差异静默平均。
- [ ] 使用注入的当前时间测试当日窗口已过、正在发生和未来三种情况，避免测试依赖真实时钟。
- [ ] 不对概率进行命名、编码或隐含表达，不把单个模型输出当成真实观测。
- [ ] 运行：`pytest tests/test_illumination.py -q`。

### Task 6: 新增 `/api/v2/illumination` 路由与契约

**Files:**
- Modify: `src/mlf/api_routes.py`
- Modify: `app.py`
- Test: `tests/test_v2_api.py`
- Test: `tests/test_app.py`
- Test: `tests/test_vercel_config.py`

**Interfaces:**
- Consumes: 查询参数 `mountain`、`viewpoint`、`target`、可选模型子集和预报天数。
- Produces: `/api/v2/illumination` JSON 响应，含太阳事件、地形、天气逐模型结果、定性状态、来源、采集时间、有效时次、缺失字段、错误和数据限制。

- [ ] 添加路由契约测试，覆盖合法组合、未知组合、非法模型/天数、未来日期、当日窗口已过和响应元数据。
- [ ] 添加上游单模型失败和所有模型失败测试，验证部分成功与稳定错误响应。
- [ ] 运行：`pytest tests/test_v2_api.py tests/test_app.py -q`，确认新路由尚不存在时失败。
- [ ] 复用现有模型注册、采集、缓存、超时、重试与并发上限，不重复实现天气客户端。
- [ ] 注册 WSGI 路由并更新必要的 Vercel 路径配置或包数据配置。
- [ ] 成功响应返回适当缓存头，含当前时间窗口筛选的响应应避免跨越过期边界的长缓存。
- [ ] 运行：`pytest tests/test_v2_api.py tests/test_app.py tests/test_vercel_config.py -q`。

### Task 7: MCP 云端报告工具接入

**Files:**
- Modify: 云端 ChatGPT MCP/Plugin 中负责日照金山摘要的工具实现与说明
- Test: MCP 工具测试或插件验收脚本

**Interfaces:**
- Consumes: `/api/v2/illumination` 结构化结果。
- Produces: 面向用户的日照金山报告，包含未来可观察时段、定性结论、天气依据、地形/太阳依据及数据不足说明。

- [ ] 确认 MCP 工具当前维护位置、部署配置和生产 API base URL，确保修改的是用户已验收的云端插件。
- [ ] 为成功、部分失败、数据不足、所有模型失败和当日窗口已过去添加工具层测试样例。
- [ ] 更新报告逻辑，让未来受光时段来自 API，不再用固定 07:00–09:00 代理窗口。
- [ ] 保留原始天气查询能力和现有工具名，报告中标明模型与更新时间，不自行推断缺失的能见度或历史概率。
- [ ] 在 MCP 可访问的测试环境验证工具调用与参数错误，再按项目现有发布流程部署。
- [ ] 执行生产验收并记录 HTTP 状态、耗时、缓存状态、太阳时段、地形状态、逐小时数组一致性及部分失败行为。

### Task 8: 全量回归、生产验收与文档更新

**Files:**
- Modify: `README.md`
- Modify: `docs/plans/2026-12-18-v2-roadmap.md`
- Create: `docs/verification/` 下的验收记录（按项目惯例）

**Interfaces:**
- Produces: 可部署的首版接口与可重复的本地/生产验收记录。

- [ ] 运行聚焦测试：`pytest tests/test_solar.py tests/test_terrain.py tests/test_fetch_mountain_forecast.py tests/test_illumination.py tests/test_v2_api.py tests/test_app.py -q`。
- [ ] 运行完整测试：`pytest -q`。
- [ ] 检查打包构建包含衍生地形数据和归属说明，未意外包含大尺寸原始 DEM。
- [ ] 部署后真实请求飞来寺至卡瓦格博组合，核对天气、太阳几何和地形状态及其来源元数据。
- [ ] 测试未来日期、当日清晨窗口已过、非法组合、单模型失败、全部模型失败和缓存行为。
- [ ] 确认新接口同时呈现 V2 逐小时模型和 Mountain-Forecast 分时段预报，注明各自海拔、时效和数据粒度。
- [ ] 回归验证 `/api/live`、`/api/v2/live`、`/api/v2/forecast`、`/api/v2/samples`。
- [ ] 记录实际数据源、时段算法限制、DEM 误差边界和未覆盖能力。根据验收结果更新路线图，不将未实测能力标记为完成。

## 外部数据参考

- [Copernicus DEM 数据集说明](https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM)
- [NASADEM SRTM 数据集](https://data.nasa.gov/dataset/nasadem-srtm-subswath-global-1-arc-second-v001)
- [NOAA Solar Calculator](https://gml.noaa.gov/grad/solcalc/)
