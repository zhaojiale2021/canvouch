<div align="center">

# CanVouch

*为每一帧作保。*

基于 DBC 的 CAN 总线 CRC / 滚动计数器校验工具，支持 BLF、ASC、MF4、TRC trace。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![CI](https://github.com/zhaojiale2021/canvouch/actions/workflows/ci.yml/badge.svg)](https://github.com/zhaojiale2021/canvouch/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/zhaojiale2021/canvouch)](https://github.com/zhaojiale2021/canvouch/releases/latest)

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

给它一个 DBC 和一份 trace：CanVouch 按信号名找出校验和与滚动计数器，
用配置的算法重算期望值，并把每个不一致写入自包含 HTML 报告。信号名规则、
Profile 和 DataID 布局都是配置而非代码。本仓库**只包含合成示例数据**。

## 🚀 快速开始

```bash
git clone https://github.com/zhaojiale2021/canvouch.git
cd canvouch
pip install -r requirements.txt
python -m cli.main run -c examples/example/config.json -v   # 280 帧、560 项校验、100% 通过

pip install -e .                                            # 可选：安装 canvouch 命令
canvouch run -c examples/example/config.json -v
canvouch validate-config examples/example/config.json
canvouch explain -c examples/example/config.json
canvouch infer -t examples/example/trace/example.blf
canvouch discover -c examples/example/config.json -t examples/example/trace/example.blf
canvouch recalc -c examples/example/config.json -t examples/example/trace/example.blf -o recalc.blf
canvouch protect -c examples/example/config.json --id 0x100 --data "00 00 00 00 00 00 00 00"
canvouch extract -t examples/example/trace/example.blf --id 0x100 -o 0x100.blf
canvouch codegen --preset CRC16/CCITT -o crc16_ccitt.h

python -m cli.main run -c examples/example/config_bad.json -v   # 失败明细 + RC 趋势
```

表格输出默认按信号汇总；加 `--show-all` 看原始 verdict，`--group-by frame`
按帧汇总。CI 门禁用 `--fail-on-failure` 或 `--min-pass-rate 99.5`
（另支持 `--junit-xml`、`--sarif`、`--baseline`，见 [CI 文档](../ci.md)）。
discover 遇到无法唯一确定的保护组会直接跳过，不会猜测。

MF4/MDF4 需要 `pip install "python-can[mf4]"`（`requirements.txt` 已包含）；
MDF3 需先转成 MDF4。完整步骤见 [五分钟上手指南](../quickstart-5min.md)。

### Docker

```bash
docker build -t canvouch .
docker run --rm -p 8000:8000 canvouch
```

## 🌐 网页版

```bash
./run_web.sh 8000          # Windows: run_web.bat 8000
# 浏览器打开 http://127.0.0.1:8000
```

选择项目（扫描 `projects/`、`examples/` 或 `CANVOUCH_PROJECTS_DIR`），上传 trace
或一键跑自带示例。**E2E 实验室**提供 Profile 画廊、可编辑字节网格、protect/verify
和 CRC 逐步寄存器视图。报告始终是单个自包含 HTML，内含分页与跨页搜索；运行历史
可对比两次校验。浏览器只发送项目 id 或上传文件，路径始终在服务端解析。

服务默认仅监听 `127.0.0.1`（可用 `CANVOUCH_WEB_HOST` 或 host 参数覆盖），且无内置
认证。需要网络暴露时应放在带认证的反向代理之后；设置 `CANVOUCH_API_TOKEN` 可要求
`/api/*` 携带 `X-API-Token` 或 Bearer。上传默认单文件 200MB、单请求 400MB
（`CANVOUCH_MAX_UPLOAD_MB` / `CANVOUCH_MAX_REQUEST_MB`）。环境变量使用 `CANVOUCH_`
前缀（`CRC_CHECKER_*` / `CRC_WEB_*` 仍兼容）。详见 [docs/web-api.md](../web-api.md)。

## ✨ 能力一览

- **E2E Profile** — P1/1A（BOTH/ALT/LOW/NIBBLE）、P2、P4、P5（含雷达 `p05r`）、
  P6、P7、P8、P11（BOTH/NIBBLE）、P22；未知 Profile 号会被跳过而不是猜测。
- **非 CRC 校验和** — SUM8、SUM8/XOR-FF、XOR8/SEED、XOR8/NIBBLE。
- **信号发现** — 前后缀正则、多实例编号、总线标记、BlockCounter 排除、DBC 注释分类，
  全部由 YAML 驱动。
- **trace 格式** — BLF、ASC、MF4/MDF4、TRC、CSV、LOG、SQLite。
- **大 trace** — 流式校验、CRC 引擎缓存、RC 趋势图抽稀、单 HTML 内嵌按需分页（不截断）；
  HTML 按帧段逐段流式写入，无需在内存中拼出整份报告。
- **报告语言** — 默认中文；可通过 `output.language: "en"`、`--report-language en`
  或网页版选项输出英文报告。
- **DataID 表** — `.xlsx`、旧版 `.xls` 和 JSON，列布局由 YAML 命名映射提供。
- **没有 DBC？** — `canvouch infer` 从 trace 推断 CRC 位置/算法及隐式 DataID；
  `canvouch discover` 从 DBC 恢复可直接运行的配置。
- **保护 / 重算** — `protect` 计算单帧 checksum；`recalc` 重写 ASC/BLF 中所有受保护帧
  （支持原地覆盖）。
- **辅助工具** — `extract` 提取指定 CAN ID 到新的 ASC/BLF（多份 trace 可输出到目录）；
  `codegen` 为任意预设或自定义参数生成 C 头文件，含常量、查找表（`--no-table` 改按位
  计算）、流式 update 和一次性校验函数。
- **AUTOSAR 风格状态** — JSON 输出包含 `Ok` / `OkSomeLost` / `Repeated` /
  `WrongSequence` / `CrcError` / `DataIdError` / `DataLengthError`。
- **结果可复现** — CLI 与网页版共用同一个 runner（`crc_checker/verify/runner.py`）。

## 🧮 支持的算法

“已用实际数据验证”指该算法在抓取的 CAN trace 上复现出了期望值；其余预设已实现并
用公开测试向量做了单元测试，但未用实际数据验证 —— `canvouch presets` 显示同样的状态。

| 预设 | 用途 | 状态 |
| --- | --- | --- |
| `CRC16/CCITT` | E2E Profile 5 / 6 | ✅ 已用实际数据验证（P5） |
| `CRC8/SAE-J1850-ZERO` | E2E Profile 1 / 1A / 11 | ✅ 已用实际数据验证 |
| `CRC8/SAE-J1850` | DBC 注释描述的校验和 | ✅ 已用实际数据验证 |
| `SUM8/XOR-FF` | 字节求和 `& 0xFF` 后再 `XOR 0xFF` | ✅ 已用实际数据验证 |
| `XOR8/SEED` | 带常量 seed 的逐字节异或 | ✅ 已用实际数据验证 |
| `SUM8` | 纯加和 `& 0xFF` | ✅ 已验证（更宽字段变体未验证） |
| `CRC8/H2F` | E2E Profile 2 / 22 及 DBC 注释校验和 | ✅ 已用实际数据验证 |
| `XOR8/NIBBLE` | 字节异或后折叠到单个半字节 | ✅ 已用实际数据验证 |
| `CRC32/AUTOSAR`、`CRC8/AUTOSAR`、`CRC16/ARC`、`CRC16/MODBUS`、`CRC32/ETHERNET`、`CRC64/AUTOSAR`、`XOR8` | — | ⚠️ 未用实际数据验证 |

详细说明、Profile 布局与参考实现见
[docs/supported-algorithms.md](../supported-algorithms.md)。

## 🧩 配置与扩展

每次校验由一个 JSON 配置文件描述（`canvouch gen-config` 会生成带注释的示例）；
[`config.schema.json`](../../config.schema.json) 是权威参考，可用于编辑器补全与校验。
主要字段为 `dbc`/`dbcs`、`crc`（preset、profiles、范围覆盖、skip）、`range`、`rc`、
`dataid`、`signals`、`filter` 和 `output`。

- **新增信号命名** — 在
  [`crc_checker/data/patterns.yaml`](../../crc_checker/data/patterns.yaml) 加正则，
  或用 `signals.patterns_file` / `signals.checksum_pattern(s)` / `signals.rc_pattern(s)`
  指定自定义规则。
- **新增 DataID 布局** — 在
  [`crc_checker/data/dataid_mappings.yaml`](../../crc_checker/data/dataid_mappings.yaml)
  加命名映射，再用 `dataid.mapping`（或 `dataid.mapping_file`）选中。
- **新增项目** — 把 `config.json`（及其引用的 DBC / DataID / trace）放进 `projects/`。
  网页版项目卡片可复制 AI 提示词自动生成。

## 📁 目录结构

```
crc_checker/            核心包
  crc/                  CRC 引擎、预设、E2E Profile、注释分类
  dbc/                  DBC 解析 + 信号解析
  dataid/               DataID Excel/JSON 解析
  trace/                trace 读取
  protect/              CRC 与滚动计数器校验器
  verify/               校验编排（CLI 与网页版共用）
  report/               自包含 HTML 报告 + RC 趋势图
  data/                 默认 patterns / DataID 映射 YAML
cli/                    Click CLI（python -m cli.main）
webapp/                 FastAPI 后端
frontend/               Vue 3 + Element Plus（dist 已提交）
examples/               合成示例项目与生成脚本
tests/                  pytest 测试
```

## 🧪 开发

```bash
pytest --tb=short --cov=crc_checker --cov=cli --cov=webapp \
  --cov-report=term --cov-fail-under=80          # CI 后端测试
pylint $(git ls-files '*.py')                     # 必须 10.00/10
cd frontend && npm run lint && npm run format:check
cd frontend && npm test && npm run test:component
cd frontend && npm ci && npm run build            # 重新构建已提交的 dist
python examples/generate_example.py               # 重新生成示例
```

CI 在 Python 3.11–3.13 上运行 pylint 与带覆盖率门槛的 pytest，另有 Windows
pytest 作业、wheel 冒烟测试以及前端 lint/测试/build 新鲜度检查。

## 🤝 贡献

欢迎提 issue / PR，提交前请运行上面的检查。当前能力与未来计划见
[docs/roadmap.md](../roadmap.md)。

## 📄 许可证

MIT。见 [LICENSE](../../LICENSE)。

---

<div align="center">

**DBC 进去，trace 进去，结论出来 —— 没有客户专用代码路径。**

[⭐ Star](https://github.com/zhaojiale2021/canvouch) · [🐛 反馈问题](https://github.com/zhaojiale2021/canvouch/issues)

</div>
