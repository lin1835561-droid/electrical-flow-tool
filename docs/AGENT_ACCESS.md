# 要料工作的 Agent 接入

Schema 仍是 **v1.18**。本文件说明工程师怎么在软件里启动要料，以及任意 Agent 怎么接入。点数和要料口径仍以 `PHASE4-INTEGRATION.md`、`SCHEMA.md`、`PHASE4_IO_BOM_SPEC.md` 为准。

架构保持：数据契约 + 元器件库适配 + 专家规格 + 工具接入层（本机 HTTP / MCP）+ 程序侧校验。不绑定某一个 Agent。

## 工程师怎么用

1. 打开电气流程工具，点顶栏 **开始要料**，再点 **启动**。
2. 不必另写提示词，也不必自己敲 `draft` / `check` / `export`。
3. 窗口显示当前环节、是否等待回复、结果文件位置，以及 Agent 读了什么、做到哪一步、输出什么、问了什么。
4. Agent 提问时，在同一窗口回复。

器件库路径可留空：先看 `ELECTRICAL_PARTS_LIB_DIR`，再看本机默认目录，最后才用仓库测试库。启动和接入都不改 `data/nodes.json`。

## 两种接法

| 接法 | 谁发起 | 上下文在哪看 |
|------|--------|----------------|
| 系统窗口 / API | 工程师在软件里点启动，Agent 调 `/api/agent/*` | 必须在本系统窗口显示，并允许回复 |
| 本机 Agent | 工程师在软件里选 Codex、WorkBuddy 或豆包工作后点启动 | 若该 Agent 自己的软件能看到工具上下文并交互，就在那里交互；若调用成功但那里看不到，仍在本系统窗口显示。本系统始终显示当前环节、是否等待回复、结果位置 |
| Agent 主动接入 | 工程师不点启动，直接让电脑上的 Agent 来干活 | Agent 先调 `attach` 或 `POST /api/agent/attach`。没有会话就从当前流程图启动；已有会话则立刻返回当前环节，并从该环节继续 |

统一工具入口是 MCP。HTTP 给不会 MCP 的调用方。

## 本机接口

HTTP（Flask，默认 `http://127.0.0.1:5000`）：

| 方法 | 路径 | 作用 |
|------|------|------|
| POST | `/api/agent/start` | 软件内启动要料 |
| POST | `/api/agent/attach` | Agent 主动接入，返回当前环节和上下文 |
| GET | `/api/agent/session` | 当前环节、是否等待回复、结果位置、窗口记录 |
| GET | `/api/agent/context` | 当前流程图、本环节规则、器件库、上一环节交接 |
| POST | `/api/agent/submit` | 提交本环节结果 |
| POST | `/api/agent/ask` | Agent 提问 |
| POST | `/api/agent/reply` | 工程师回复 |
| GET | `/api/agent/parts?q=` | 查当前器件库 |
| POST | `/api/agent/mcp` | MCP JSON-RPC（HTTP） |

MCP stdio：`python tools/agent_mcp.py`。工具：`attach`、`get_current_stage`、`get_stage_context`、`search_parts`、`ask_user`、`submit_stage_output`。

接入后 Agent 必须拿到：当前流程图、本环节规则、器件库。编码只从当前库查，禁止编造。

## 五个环节

与 `PHASE4-INTEGRATION.md` §4.5 相同：

1. Agent 初看流程图。提交 `findings`。
2. 程序打底，写出待判断项。
3. Agent 补齐判断。提交 `resolutions`。
4. 程序硬校验并导出 CSV。
5. Agent 终审和系统自检。提交 `summary` 与 `system_suggestions`。

每个环节有自己的规则。进入下一环节时新开 `conversation_id`。交接只带已确认决定、清单摘要、IO、结果路径和未解决问题，不带上一环节全文记录，避免越积越长。

环节 2 和 4 由程序执行。Agent 提交环节 1 或 3 之后，程序自动跑脚本并进入下一 Agent 环节。

## 本机 Agent 配置要点

Codex（项目或用户 `config.toml`）：

```toml
[mcp_servers.electrical-flow]
command = "python"
args = ["tools/agent_mcp.py"]
```

WorkBuddy 用户级 `~/.workbuddy/mcp.json` 使用 stdio `command` / `args`。按仓库记忆约定，不改项目里的 `.workbuddy/`。

豆包工作：自定义连接器选 **STDIO**，命令指向 `python tools/agent_mcp.py`。官方把 HTTP 连接器写成连接云端程序；本工具的 HTTP MCP 在本机 `/api/agent/mcp`，能否被豆包工作当作本地 HTTP 接入，要在用户电脑上补测。

首次把 MCP 配进上述软件，仍可能要在该软件里确认一次。配好之后，工程师只点启动，或直接对那个 Agent 说去电气流程工具干活。

## 验证状态（写文档时）

| 对象 | 结果 |
|------|------|
| 系统窗口 / API | 自动化测试和浏览器操作已通过：能启动、能看上下文、能回复 |
| MCP stdio / HTTP | 自动化测试通过。Codex CLI 0.179.0 能 `mcp add` 并列出本机 stdio 服务 |
| Codex 对话界面是否展示工具上下文 | 云端没有 Codex 登录，未做真机对话。官方文档写明支持 MCP。用户电脑上需补测 |
| WorkBuddy | 云端未安装该桌面软件，未验证。官方文档写明支持 stdio MCP。替代接法：本系统窗口 + API，或用户级 `mcp.json` |
| 豆包工作 | 云端未安装该桌面软件，未验证。官方文档写明自定义连接器支持 STDIO。替代接法同上。HTTP 连接器是否能指向本机地址需在用户电脑上补测 |

`AGENTS.md` 仍写着禁止接入网络服务和云端 API。本次实现只提供本机接口和本机 Agent 启动，不在本工具里调用云端模型。若某个本机 Agent 自己走云端推理，那是该 Agent 的运行方式，不是本工具新增的云端接口。
