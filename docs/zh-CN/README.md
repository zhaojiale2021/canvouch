<div align="center">

# CanVouch

*为每一帧作保。*

基于 DBC 的 CAN 总线 CRC / 滚动计数器校验工具，支持 BLF、ASC、MF4、TRC trace。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![CI](https://github.com/zhaojiale2021/canvouch/actions/workflows/ci.yml/badge.svg)](https://github.com/zhaojiale2021/canvouch/actions/workflows/ci.yml)

[English](../../README.md) | [🌍 中文](./README.md)

</div>

---

| 项目配置校验 | E2E 实验室 |
| --- | --- |
| ![项目选择与 trace 上传](../screenshots/web-ui.png) | ![E2E Profile 与 PDU 保护实验室](../screenshots/e2e-lab.png) |
| **通过结果** | **失败诊断** |
| ![校验通过汇总](../screenshots/web-ui-result.png) | ![CRC 与滚动计数器失败明细](../screenshots/web-ui-failure.png) |
| **自包含 HTML 报告（单文件内嵌分页）** | |
| ![含帧明细和趋势图的 HTML 报告](../screenshots/report.png) | |

---

给它一个 DBC 和一份 trace：它按信号名找出校验和与滚动计数器，用配置的算法计算期望值，
逐帧对比并生成自包含的 HTML 报告。没有车型相关的硬编码 —— 信号名匹配规则和 DataID
表格布局都是配置文件。

本仓库**只包含合成示例数据**。

## 🚀 30 秒上手

```bash
git clone https://github.com/zhaojiale2021/canvouch.git
cd canvouch
pip install -r requirements.txt

# 跑自带示例（CLI；无需打包，也没有 .exe）
python -m cli.main run -c examples/example/config.json -v

# 可选：安装 canvouch 命令
pip install -e .
canvouch run -c examples/example/config.json -v
canvouch presets
canvouch inspect examples/example/dbc/network.dbc
canvouch validate-config examples/example/config.json
canvouch explain -c examples/example/config.json
canvouch infer -t examples/example/trace/example.blf
canvouch discover -c examples/example/config.json -t examples/example/trace/example.blf
```

预期结果：280 帧、560 项校验、100% 通过。

```bash
# 故意出错的示例 → 失败明细 + RC 错误趋势
python -m cli.main run -c examples/example/config_bad.json -v
```

表格输出默认按信号汇总（按样本计数，并给出首次失败时间），大 trace 上 CRC
坏了也不会一帧一行。加 `--show-all` 查看原始 verdict 列表，`--group-by frame`
改为按帧汇总，`--only-failures`（`canvouch verify` 上可用，或配置里的
`output.only_failures`）只看失败信号。作为 CI 门禁：
`--fail-on-failure` 有任何失败就退出 1，`--min-pass-rate 99.5`
低于阈值退出 1（`canvouch verify` 同样支持）。

`canvouch validate-config` 不解析 trace，只检查路径、工作表、列映射和输出目录；
`canvouch explain`（或 `inspect --config`）会打印每个保护组实际使用的算法、
E2E profile、CRC 范围、DataID 值/来源和计数器上限。
`canvouch discover` 的多个候选若无法唯一识别，或生成配置的键发生冲突，
会将对应保护组列入 `crc.skip`；使用前必须人工确认。
CI 可用 `--min-coverage`、`--min-protected-id-coverage` 和
`--min-signal-coverage` 启用逐通道帧、受保护 ID 及实际信号校验覆盖门禁，
具体口径与基线规则见
[CI 文档](../ci.md)。

```bash
canvouch run -c examples/example/config.json --fail-on-failure
```

MF4/MDF4 需要 python-can 的可选 reader；`requirements.txt` 已包含。MDF3 需先
转换为 MDF4（python-can 的 reader 只提取 MDF4 中的 CAN 日志）。若只执行
`pip install -e .`，请补 `pip install "python-can[mf4]"`（或
`pip install -e ".[mf4]"`）。

### Docker

```bash
docker build -t canvouch .
docker run --rm -p 8000:8000 canvouch
```

镜像内置合成的示例项目并在 8000 端口提供网页版。推送 `v*` tag 会触发
`release.yml`：先校验 tag 与 `crc_checker.__version__`、`frontend/package.json`
一致并跑测试，再把 wheel 发布到 PyPI、镜像发布到 GHCR，最后用生成的发布说明
创建 GitHub Release（PyPI trusted publisher 需在仓库设置里配置一次）。

wheel 不包含 `examples/`。只执行 `pip install canvouch[web]` 时项目列表为空：
把 `CANVOUCH_PROJECTS_DIR` 指向项目目录（每个项目含 `config.json` 及其引用的 DBC/DataID/trace），
或在项目卡片里复制 AI 助手的提示词来生成配置。

## 🌐 网页版

```bash
./run_web.sh 8000          # Windows: run_web.bat 8000
# 浏览器打开 http://127.0.0.1:8000
```

选择**项目 id** 并上传 trace，或一键校验项目自带的示例 trace，不需要先下载再上传。
项目卡片里还可以复制一段提示词，让 AI 助手根据 DBC 生成 `config.json`。
浏览器只提交项目 id 或上传文件，路径始终在服务端解析。**E2E 实验室**标签页提供
Profile 画廊、可编辑字节网格、protect/verify 和 CRC 逐步寄存器视图。报告始终是
单个自包含 HTML 文件：大报告在文件内分页（gzip 页内嵌、按需渲染，不截断数据），
搜索可跨页。运行历史卡片可对比两次已完成校验（`GET /api/runs`）。
项目从 `projects/` 扫描（不存在时用 `examples/`，可用
`CANVOUCH_PROJECTS_DIR` 覆盖）。Vue 前端产物 `webapp/static/dist` 已提交，部署机
无需 Node。启动脚本默认仅监听 `127.0.0.1`；可传入 host 参数或设置 `CANVOUCH_WEB_HOST`
显式开放局域网访问。网页版默认没有认证；设置 `CANVOUCH_API_TOKEN` 后所有
`/api/*` 请求都必须带 `X-API-Token`（或 `Authorization: Bearer`），页面在版本弹窗里
填写并保存在 localStorage。网络暴露时仍应放在带认证的反向代理或等效访问控制后。
上传默认单文件 200MB、单请求 400MB（`CANVOUCH_MAX_UPLOAD_MB` /
`CANVOUCH_MAX_REQUEST_MB`）。
详见 [docs/web-api.md](../web-api.md)。

服务端环境变量统一使用 `CANVOUCH_` 前缀（`CANVOUCH_DATA_DIR`、`CANVOUCH_PROJECTS_DIR`、`CANVOUCH_API_TOKEN`、`CANVOUCH_MAX_UPLOAD_MB`、`CANVOUCH_MAX_REQUEST_MB`）；改名前的 `CRC_CHECKER_*` / `CRC_WEB_*` 仍作为兼容回退。

## 🌟 能力一览

| 需求 | 工具提供 |
| --- | --- |
| **自动识别保护信号** | 前缀（`Checksum_*`、`CRC_*`）与后缀（`*_CRC`、`*_Counter`）、多 E2E 实例、传感器总线标记、BlockCounter 排除 —— 全部由 YAML 正则驱动 |
| **E2E Profile 校验** | Profile 5（CRC16/CCITT，DataID 追加，字节交换）及雷达变体 `p05r`（计数器字节作为 trailer，DataID 高字节在前）、Profile 1/1A BOTH/ALT/LOW/NIBBLE（CRC8/SAE-J1850-ZERO）、Profile 2（CRC8/H2F，16 字节 DataIDList 按计数器索引）、Profile 4（CRC32/AUTOSAR，显式 DataID）、Profile 6（CRC16/CCITT，DataID 高字节在前追加）、Profile 7（CRC64/AUTOSAR，显式 32 位 DataID）、Profile 8（CRC32/AUTOSAR，显式 4/4/4/4 头）、Profile 11 BOTH/NIBBLE、Profile 22（CRC8/H2F + DataIDList）；其余 Profile 号会被跳过而不是猜测 |
| **非 CRC 校验和** | SUM8、SUM8/XOR-FF、XOR8/SEED、XOR8/NIBBLE，可按 DBC 注释逐报文选择 |
| **多种 trace 格式** | BLF、ASC、MF4/MDF4、TRC、CSV、LOG、SQLite（MF4/MDF4 需要 `python-can[mf4]`） |
| **大 trace** | 流式校验、CRC 引擎缓存、RC 趋势图抽稀、单 HTML 内嵌分页按需渲染（不截断数据） |
| **CI 门禁** | `--fail-on-failure` / `--min-pass-rate`；帧上限截断一定会提示 |
| **DataID 表** | `.xlsx`、旧版 `.xls` 与预处理 JSON；列布局由 YAML 命名映射提供 |
| **结果可复现** | CLI 与网页版共用同一个 runner（`crc_checker/verify/runner.py`） |
| **E2E 状态模型** | CRC/计数器 verdict 带 `Ok` / `OkSomeLost` / `Repeated` / `WrongSequence` / `CrcError` / `DataIdError` / `DataLengthError`，支持 `rc.max_gap` / `rc.max_delta` 与超时重同步 |
| **保护 / 重算** | `canvouch protect` 计算单帧 checksum；`canvouch recalc` 重写 ASC/BLF 中所有受保护帧的 CRC（支持原地覆盖） |
| **Web E2E 实验室** | Profile 画廊、可编辑字节网格、protect/verify、CRC 逐步寄存器视图，全部走后端 Python 引擎 |

## 🧮 支持的算法

“已用实际数据验证”指该算法在开发过程中用抓取的 CAN trace 复现出了期望值；
其余算法只做了单元测试与公开测试向量，**未用实际数据验证** ——
`canvouch presets` 会逐条显示同样的状态。

| 预设 | 用途 | 状态 |
| --- | --- | --- |
| `CRC16/CCITT` | AUTOSAR E2E Profile 5 / 6 | ✅ 已用实际数据验证（P5） |
| `CRC8/SAE-J1850-ZERO` | AUTOSAR E2E Profile 1 / 1A / 11（BOTH/ALT/LOW/NIBBLE） | ✅ 已用实际数据验证 |
| `CRC8/SAE-J1850` | DBC 注释描述的校验和 | ✅ 已用实际数据验证 |
| `SUM8/XOR-FF` | 字节求和 `& 0xFF` 后再 `XOR 0xFF` | ✅ 已用实际数据验证 |
| `XOR8/SEED` | 带常量 seed 的逐字节异或 | ✅ 已用实际数据验证 |
| `SUM8` | 纯加和 `& 0xFF` | ✅ 已验证（更宽字段变体未验证） |
| `CRC8/H2F` | AUTOSAR E2E Profile 2 / 22 及 DBC 注释校验和 | ✅ 已用实际数据验证 |
| `XOR8/NIBBLE` | 字节异或后折叠到单个半字节 | ✅ 已用实际数据验证 |
| `CRC8/AUTOSAR`、`CRC16/ARC`、`CRC16/MODBUS`、`CRC32/AUTOSAR`、`CRC32/ETHERNET`、`CRC64/AUTOSAR`、`XOR8` | — | ⚠️ 未用实际数据验证 |

详细说明与“转正”清单：[docs/supported-algorithms.md](../supported-algorithms.md)。

### 参考实现

Profile 布局与已知答案向量对照了以下独立实现；未内嵌其代码，也不包含任何客户数据。

| 项目 | 语言 / 许可 | 用途 |
| --- | --- | --- |
| [zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) | Python + C，MIT | P01/P02/P04/P05/P06/P07/P11 的参考向量与 protect/check 布局 |
| [handohun/autosar-e2e](https://github.com/handohun/autosar-e2e) | Rust，MIT OR Apache-2.0 | P08/P22 参考向量与 E2E 状态语义的二次对照 |
| [isaac-fraser-work/e2e-analyzer](https://github.com/isaac-fraser-work/e2e-analyzer) | Python，MIT | 实验性无 DBC E2E 参数推断流程参考 |
| [CedricWangRS/E2ELab](https://github.com/CedricWangRS/E2ELab) | HTML/JS，MIT | E2E 实验室 UI 参考（其 profile 元数据不作为算法依据） |
| [turlamai/crc](https://github.com/turlamai/crc) | Racket，MIT | 更广的 CRC 目录 / check 值对照候选 |

## 🧩 不改代码的扩展方式

**新增信号命名** —— 在
[`crc_checker/data/patterns.yaml`](../../crc_checker/data/patterns.yaml)
里加一条正则：

```yaml
checksum:
  prefix: ['(?i)^(checksum|check_sum|crc|e2e_crc)']
  suffix: ['(?i)(_crc|_checksum|_chks)([0-9_]*)$']
rolling_counter:
  prefix: ['(?i)^(rolling.?counter|rc_|alive.?counter)']
  suffix: ['(?i)(_counter|_cntr|_msgcntr)([0-9_]*)$']
  exclude: ['(?i)block_?counter']
```

也可以用 `signals.patterns_file` 指向自己的 YAML，或在 config 里用
`signals.checksum_patterns` / `signals.rc_patterns` 内联扩展。

**新增 DataID 表格布局** —— 在
[`crc_checker/data/dataid_mappings.yaml`](../../crc_checker/data/dataid_mappings.yaml)
里加一个命名映射，然后用 `dataid.mapping` 选中；独立文件用
`dataid.mapping_file`。内置名称：`hi_lo_two_cols`、`single_16bit`、`generic_abc`、
`simple_8bit`、`description_regex`。

**新增项目** —— 把 `config.json`（以及它引用的 DBC/DataID/trace）放进 `projects/`。

### 用 AI 助手生成项目配置

复制下面的提示词，并附上或提供 DBC、trace 和可选的 DataID 文件：

```text
请为我的 CAN 数据创建一个 CanVouch 项目配置。

请完成：
1. 识别 DBC 文件、trace 文件以及可选的 DataID Excel/JSON 输入。
2. 检查 DBC 中的保护信号，并建议 CRC preset、校验范围和 DataID 布局。
3. 生成 config.json，包含路径、算法参数、帧过滤和 HTML 输出。
4. 所有输入路径都相对于生成的配置文件。
5. 标注需要人工确认的假设及原因。
6. 验证最终 JSON，并给出准确的 canvouch run -c <config> -v 命令。
```

## ⚙️ 配置

每次校验由一个 JSON 配置文件描述（`canvouch gen-config` 会生成带注释的示例）。
主要字段：

| 段 | 字段 | 说明 |
| --- | --- | --- |
| 顶层 | `dbc` / `dbcs` | 单个 DBC 路径，或文件/目录列表 |
| | `dbc_merge` | 合并多个 DBC 为一个映射，而不是按通道选择 |
| | `dbc_channels` | 显式 channel → DBC 映射（如 `{"0": "vehicle.dbc", "1": "radar.dbc"}`）；未映射通道保持未校验，并在覆盖率里明确标出 |
| `crc` | `preset` | 预设名；`custom` 表示内联参数 |
| | `auto_classify` / `message_profiles` | 按 DBC 注释选算法或逐报文指定 Profile |
| | `profiles` / `dataid_lists` | 按 Profile 覆盖及 Profile 2/22 DataID 列表 |
| | `range_overrides` / `skip` | 逐报文范围 / 不校验的信号 |
| `range` | `mode` | `exclude_crc` / `full_payload` / `custom_range` / `segment`（校验信号所在的固定长度块，默认 8 字节） |
| | `start_byte` / `end_byte` | `custom_range` 的起止字节（`-1` = 帧尾） |
| `dataid` | `json` / `xlsx` | 预处理 JSON（快）或 Excel 源表 |
| | `mapping` / `mapping_file` | DataID 列布局 |
| | `position` / `byte_order` / `default` | `prepend`/`append`、`lo_hi`/`hi_lo`、未匹配时的默认 DataID |
| `signals` | `patterns_file` | 自定义信号名 YAML |
| | `checksum_pattern(s)` / `rc_pattern(s)` | 正则覆盖 |
| `filter` | `frame_ids` / `max_frames` | CAN ID 过滤；帧上限（`0` = 不限，默认 6000） |
| `rc` | `max_valid` / `max_gap` | 计数器最大值及允许的丢帧数 |
| | `resync_after_s` / `cycle_gap_factor` / `skip_when` | 重同步及按报文跳过规则 |
| `output` | `format` / `file` / `only_failures` | `table`、`html` 或 `json`、输出路径、只写失败帧 |
| | `max_report_sections` | 单个 HTML 报告内部每页帧段数（默认 1000；内嵌分页按需渲染、不截断；0 = 全部单页） |

完整字段及校验约束见 [`config.schema.json`](../../config.schema.json)，
编辑器可用它提供补全和校验；`canvouch gen-config` 可生成带说明的示例。

`output.format` 设为 `json`（或命令行 `--output json --json-file result.json`）
会输出带 `schema_version: 1` 的机器可读文档，便于接入 CI 看板或自定义报表；
`--only-failures` 只裁剪明细行，汇总计数保持完整。

## 📁 目录结构

```
crc_checker/            核心包
  crc/                  CRC 引擎、预设、E2E Profile、注释分类
  dbc/                  DBC 解析 + 信号解析
  dataid/               DataID Excel/JSON 解析
  trace/                trace 读取（BLF/ASC/MF4/MDF4/TRC/CSV/LOG/SQLite）
  protect/              CRC 与滚动计数器校验器
  verify/               校验编排（CLI 与网页版共用）
  report/               自包含 HTML 报告 + RC 趋势图
  data/                 随包发布的 patterns / DataID 映射默认值
cli/                    Click CLI（python -m cli.main）
webapp/                 FastAPI 后端
frontend/               Vue 3 + Element Plus 源码
examples/               合成示例项目与生成脚本
tests/                  pytest 测试
```

## 🧪 开发

```bash
pytest --tb=short --cov=crc_checker --cov=cli --cov=webapp \
  --cov-report=term --cov-fail-under=80          # CI 后端测试命令
pylint $(git ls-files '*.py')                     # 必须 10.00/10
cd frontend && npm run lint                       # eslint
cd frontend && npm run format:check               # prettier 格式检查
cd frontend && npm test                           # node --test(纯逻辑单测)
cd frontend && npm run test:component             # vitest 组件冒烟测试
cd frontend && npm ci && npm run build            # 重新构建 dist
python examples/generate_example.py               # 重新生成示例
```

CI 在 Python 3.11 上运行 pylint，在 3.11、3.12、3.13 上运行带覆盖率门槛的
pytest；另有一个 Windows pytest 作业、wheel 冒烟测试，以及前端 lint、单测、
组件测试和 `webapp/static/dist` 新鲜度检查。pre-push 钩子会运行 pylint 和同样
要求 80% 覆盖率的后端 pytest；安装了 `uv` 时使用 Python 3.11，否则使用当前
Python 环境。钩子不替代完整 CI 矩阵或前端检查。

## 🤝 贡献

欢迎提 issue / PR。提交前请运行上面的开发检查；CI 还会覆盖 Python 矩阵、Windows、
前端检查和已提交 `dist` 的新鲜度。计划方向与已知问题见
[docs/roadmap.md](../roadmap.md)。

## 📄 许可证

MIT。见 [LICENSE](../../LICENSE)。

---

<div align="center">

**DBC 进去，trace 进去，结论出来 —— 没有客户专用代码路径。**

[⭐ Star](https://github.com/zhaojiale2021/canvouch) · [🐛 反馈问题](https://github.com/zhaojiale2021/canvouch/issues)

</div>
