# 要料打底与硬校验

Schema 仍是 **v1.18**。本文件只说明请购清单怎么从流程图打底、怎么校验、怎么导出。点数规则仍以 `SCHEMA.md` 和 `PHASE4-INTEGRATION.md` §3 为准，打底不改节点文件，也不改 `SCHEMA_VERSION`。

选型口径见 `PHASE4-INTEGRATION.md` §4.4、§4.5 和 `SCHEMA.md` §6.2。实现入口：

| 入口 | 做什么 |
|------|--------|
| `core/parts_draft.py` | 读流程图、规则包和器件库，输出已定行、不进行、`pending_decisions` |
| `core/parts_check.py` | 核对编码、数量、库内必配、机械供货项 |
| `core/parts_api.py` | `POST /api/parts/draft`、`/check`、`/export` |
| `tools/parts_list.py` | 子命令 `draft`、`check`、`export` |
| `core/parts_rules.default.json` | 默认可替换规则包。可用环境变量 `ELECTRICAL_PARTS_RULES_PATH` 覆盖 |
| `core/agent_api.py` | 软件内启动要料、上下文窗口、Agent 主动接入。见 `docs/AGENT_ACCESS.md` |
| `tools/agent_mcp.py` | 本机 MCP stdio 入口 |

## 器件库

内部一条物料只有 `code`、`name`、`model`、`category`、`notes`、`specs`、`fit`、`accessories`、`source_file`。编码不写在 Python 里，打底时按规则包里的型号关键字到当前库里查找。

| 适配器 | 读什么 |
|--------|--------|
| 佳龙 7 列 Markdown | 目录下表头为「物料编码 / 物料名称 / 型号 / 配套/对应 / 选型要点 / 适配 / 备注」的 `.md`。单元格里的 `<br>` 和列对齐空格会去掉。`【必选】`、`【配套】` 记入配套关系。没有这组表头的文件（选型手册、选型参照表、气缸磁性开关对照表、体检报告）跳过 |
| CSV | 默认识别 `物料编码` 等中文列，也可用 `column_map` 把 `code`/`name`/`model` 指到自己的列名 |
| JSON | 数组，或 `parts` 数组。同样支持 `column_map` |

库路径：请求参数 `lib_dir`，或环境变量 `ELECTRICAL_PARTS_LIB_DIR`。规则包路径：`rules_path`，或 `ELECTRICAL_PARTS_RULES_PATH`。

## 打底

输入可以是节点数组，或带 `nodes` 的工程对象。PLC 品牌写在 `project.plc_brand`，没有就进待判断项，不默认猜一个品牌。

规则包覆盖的默认件包括：端子台单相滤波、3 孔柜内插座、0.5m K 型热电偶、220V 控制引出只加 1 座 1 芯熔断器（加热棒回路不加）、端子排按外部 IO 粗估并标「初估·待画图反推」、伺服变压器按伺服总功率 ×1.3、西门子继电器带对应底座、有继电器模组就带库内必选模组线、磁性开关只选两线、默认触摸屏跟 PLC 品牌、气压和吸盘负压归机械供、多套加热共用 1 个温度到达 DI。

下面这些不中断打底，写入 `pending_decisions`（节点号、元件、原因、建议确认的问题）：

- 规则包没覆盖的新元件，例如安全光幕、称重
- 缺关键参数，例如三相电机没写功率、气缸没写型号
- 疑似画岔，例如步骤名是通大气/破真空，却没有整台勾选 `break_only`
- 流程图没给 PLC 品牌，或库里同一规则对上不止一个编码

`resolutions` 回填后再算一遍。常用补丁：

```json
[
  {"kind": "break_only", "node_id": 14, "value": true},
  {"kind": "plc_brand", "value": "欧姆龙"},
  {"kind": "use_part", "pending_id": "unknown-det-1-安全光幕", "code": "<库内编码>", "qty": 1},
  {"kind": "set_power", "node_id": 2, "value": 750}
]
```

`break_only` 会写到该关联设备的每一步，只影响本次打底用的副本，不改 `data/nodes.json`。

## 硬校验

`ok` 为真表示没有硬错误。未解决的待判断项放在 `pending_decisions`，并记一条 warning，不把已经对上的编码判成假编码。

硬错误：

- 编码不在当前器件库
- 数量不是正整数
- 库内标注 `【必选】` 或 `【配套】` 的配套件缺失，或数量和主件不一致。用 `/` 隔开的是多选一。端子排的端板、隔板数量留到画图再定，选型阶段不因这些附件缺失而失败
- 压力开关、名称写成主气压或负压开关的行，出现在电气清单里

## 导出

CSV 列为：分类、物料编码、物料名称、型号、数量、选型依据、状态、初估标记。文件是 UTF-8，带 BOM，方便 Windows Excel 打开。已定行和不进清单的行都导出。

## 验收

在仓库根目录：

```bash
python -m unittest discover -s tests
```

`tests/test_parts_draft.py` 用 `tests/fixtures/flow_54_steps.json` 和 `tests/fixtures/parts_library/`。原始 54 步图能标出 `#14` 的单独破真空待判断。补上 `break_only` 和 PLC 品牌欧姆龙之后，已定 27 行的编码、数量、端子排 40 片且带初估标记，与已定版清单一致；6 行不进电气清单；硬校验 `ok` 为真。

软件内启动和 Agent 接入见 `docs/AGENT_ACCESS.md`。`tests/test_agent_access.py` 覆盖 API 上下文窗口、当前环节任务、主动接入、把任务交给本机进程、环节交接，以及 54 步图与另一张流程图。
