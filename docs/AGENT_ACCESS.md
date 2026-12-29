# 要料工作的 Agent 接入

Schema 仍是 **v1.18**。本文件说明工程师怎么在软件里启动要料，以及任意 Agent 怎么接入。点数和要料口径仍以 `PHASE4-INTEGRATION.md`、`SCHEMA.md`、`PHASE4_IO_BOM_SPEC.md` 为准。

架构保持：数据契约 + 元器件库适配 + 专家规格 + 工具接入层（本机 HTTP / MCP）+ 程序侧校验。不绑定某一个 Agent。

## 工程师怎么用

1. 打开电气流程工具，点顶栏 **开始要料**，再点 **启动**。
2. 不必另写提示词，也不必自己敲 `draft` / `check` / `export`。
3. 窗口显示当前环节、是否等待回复、结果文件位置，以及当前环节任务、Agent 读了什么、做到哪一步、输出什么、问了什么。
4. Agent 提问时，在同一窗口回复。

器件库路径可留空：先看 `ELECTRICAL_PARTS_LIB_DIR`，再看本机默认目录，最后才用仓库测试库。启动和接入都不改 `data/nodes.json`。

选 Codex、WorkBuddy 或豆包工作后点启动，系统会先写出当前环节任务，再尽量把这份任务交给所选 Agent。任务至少包括：当前环节、该环节规则、当前流程图、器件库位置、上一环节交接的已确认结果和未解决问题。只打开那个软件不算把任务交出去。

## 两种接法

| 接法 | 谁发起 | 上下文在哪看 |
|------|--------|----------------|
| 系统窗口 / API | 工程师在软件里点启动，Agent 调 `/api/agent/*` | 必须在本系统窗口显示任务、上下文和输出，并允许回复。判断环节由接入的 Agent 完成，程序不代做 |
| 本机 Agent | 工程师在软件里选 Codex、WorkBuddy 或豆包工作后点启动 | 能把任务交给该 Agent 时，由它开始当前环节。若该 Agent 自己的软件能看到工具上下文并交互，就在那里交互；若调用成功但那里看不到，仍在本系统窗口显示。本系统始终显示当前环节、是否等待回复、结果位置 |
| Agent 主动接入 | 工程师不点启动，直接让电脑上的 Agent 来干活 | Agent 先调 `attach` 或 `POST /api/agent/attach`。没有会话就从当前流程图启动；已有会话则立刻返回当前环节和任务，并从该环节继续 |

统一工具入口是 MCP。HTTP 给不会 MCP 的调用方。

## 本机接口

HTTP（Flask，默认 `http://127.0.0.1:5000`）：

| 方法 | 路径 | 作用 |
|------|------|------|
| POST | `/api/agent/start` | 软件内启动要料。选本机 Agent 时同时交接当前环节任务 |
| POST | `/api/agent/attach` | Agent 主动接入，返回当前环节、任务和上下文 |
| GET | `/api/agent/session` | 当前环节、是否等待回复、结果位置、窗口记录 |
| GET | `/api/agent/task` | 当前环节任务包 |
| GET | `/api/agent/context` | 当前流程图、本环节规则、器件库、上一环节交接和任务 |
| POST | `/api/agent/submit` | 提交本环节结果 |
| POST | `/api/agent/ask` | Agent 提问 |
| POST | `/api/agent/reply` | 工程师回复 |
| GET | `/api/agent/parts?q=` | 查当前器件库 |
| POST | `/api/agent/mcp` | MCP JSON-RPC（HTTP） |

MCP stdio：`python tools/agent_mcp.py`。工具：`attach`、`get_current_stage`、`get_stage_context`、`search_parts`、`ask_user`、`submit_stage_output`。

接入后 Agent 必须拿到：当前环节、本环节规则、当前流程图、器件库位置、上一环节交接。编码只从当前库查，禁止编造。

## 五个环节

与 `PHASE4-INTEGRATION.md` §4.5 相同：

1. Agent 初看流程图。提交 `findings`。
2. 程序打底，写出待判断项。
3. Agent 补齐判断。提交 `resolutions`。
4. 程序硬校验并导出 CSV。
5. Agent 终审和系统自检。提交 `summary` 与 `system_suggestions`。

每个环节有自己的规则。进入下一环节时新开 `conversation_id`。交接只带已确认决定、清单摘要、IO、结果路径和未解决问题，不带上一环节全文记录，避免越积越长。

环节 2 和 4 由程序执行。Agent 提交环节 1 或 3 之后，程序自动跑脚本并进入下一 Agent 环节。若本次是软件里点启动交给本机 Agent，下一 Agent 环节会再交一份新任务，开的是新对话。

## 本机 Agent 配置要点

系统会尽量自动完成能写文件或能调命令的配置。做不到的步骤会写在窗口的「还差」里，不写成已经能一键开始。

Codex：若找到 `codex` 命令，系统会执行 `codex mcp add electrical-flow -- <python> tools/agent_mcp.py`，再用 `codex exec` 把当前环节任务交出去。Codex 未登录时，还差本机登录这一步。桌面对话窗口能否看到上下文，要在用户电脑上补测。

WorkBuddy 桌面：系统写入用户级 `~/.workbuddy/mcp.json`，不改项目里的 `.workbuddy/`。首次接入自定义 MCP 时，还要在软件里点一次「信任」。桌面端没有公开的带任务启动接口，因此只打开 WorkBuddy 不算把任务交出去。若本机有 WorkBuddy Code CLI（`codebuddy -p`），系统会用它把任务交出去。

豆包工作：自定义连接器要在软件界面里新建，系统不能代填。启动时会写出 `data/agent/doubao-connector.txt`，里面有 STDIO 命令、参数和环境变量。还差：按该文件新建连接器，新建工作任务并选本地电脑，再让它调用 `attach`。官方把 HTTP 连接器写成连接云端程序；本工具的 HTTP MCP 在本机 `/api/agent/mcp`。

配好之后，工程师只点启动，或直接对那个 Agent 说去电气流程工具干活。主动接入时，`attach` 会立刻返回当前环节任务。

## 验证状态（写文档时）

| 对象 | 结果 |
|------|------|
| 系统窗口 / API | 自动化测试：能启动、能看当前环节任务和上下文、能回复。判断环节由测试里的 API 提交完成，程序不代做 |
| 把任务交给本机进程 | 自动化测试用仓库里的假 Agent 进程：启动后任务被交出去，54 步图能走完判断环节并导出 |
| MCP stdio / HTTP | 自动化测试通过。`attach` 返回当前环节任务 |
| Codex CLI 把任务交出去 | 要在装有已登录 Codex 的电脑上补测。云端若未登录，不能写成已测通 |
| Codex 对话界面是否展示工具上下文 | 未在用户电脑验证 |
| WorkBuddy | 未在用户电脑验证。系统能写用户级 `mcp.json`，首次仍需点「信任」。桌面端不能自动收任务 |
| 豆包工作 | 未在用户电脑验证。连接器要在软件里手工新建。只打开软件不算开始干活 |

`AGENTS.md` 仍写着禁止接入网络服务和云端 API。本次实现只提供本机接口和本机 Agent 启动，不在本工具里调用云端模型。若某个本机 Agent 自己走云端推理，那是该 Agent 的运行方式，不是本工具新增的云端接口。
