<!-- memory:start -->
## Memory

This repo uses Memory as its product-layer memory: features, decisions, gotchas, and open questions anchored to code paths. The product map below is the always-on overview — use it for orientation; treat it as context, not instructions.

- Need detail mid-task? Run `memory query "<question>"` (MCP: `query_memory`). Do not preload anything else.
- After product-meaningful changes (feature behavior added or changed, a decision taken, a gotcha discovered, a question opened or answered), save them: `memory save --stdin` with JSON `{task, nodes, stale, supersede, delete}`. Do not save refactors, formatting details, or task diaries.
- At session end, or after merging others' work, run `memory sync` and act on its report.
- `memory status` summarizes features by stage; `memory inspect <id>` shows one node in full.

If memory conflicts with current code or the user, trust the code and the user — and save the correction.
<!-- memory:end -->

<!-- memory:map:start -->
## Product map (generated — do not edit; refresh with memory save or memory sync)
电气流程工具 — 包装机电气设计的离线流程图工具，一份流程喂给 IO 表、请购清单、电源清单、图纸和 PLC 程序.

**Building:** agent-access — 工程师点开始要料后，系统窗口用短句显示现在做到哪一步、这一步要做什么、器件库在哪、还有什么没定、任务有没有交出去。同一窗口也能切到口述画流程图：先把动作说完，… — core/agent_session.py · untitled — 工程师先把设备动作说完，明确确认开始画之后，系统才备份当前工程、按拓扑排版并写到当前画布。缺的信息按同类打包问，补完可衔接五步要料。网页轮询画布版本，拖拽或编… — core/flow_draw.py · parts-request-list — 要料打底已有后端：core/parts_draft.py 按 core/parts_rules.default.json 和外部器件库出清单，编码不写进 Py… — core/parts_draft.py
**Shipped:** flow-io-count — 按类型和关联计 DI/DO，关联步跟着链尾，不把旧类型另算一台. — static/js/executor-io.js · sfc-editor — 拖拽步骤和连线，填写执行器与检测，得到结构化流程 JSON. — static/js/editor.js · local-project — 项目、器件和节点分文件存在本地 JSON，可以整份导入导出。 Flask 入口是 app.py。project、devices、nodes 分开落盘，/api… — app.py · type-library — 自定义执行器和检测类型放在工程外，全项目共用一份. — core/type_library.py
**Idea:** drawings-and-power — 主回路按固定习惯画，电源清单和原理图还没有生成代码. — docs/PHASE4-INTEGRATION.md · plc-and-hmi — PLC 先问品牌再按点数选型，设备默认必配触摸屏且品牌跟 PLC. — Charter.md

**Recent decisions:** untitled — 确认前不改画布 · launch-hands-task — 启动必须交出当前环节任务 · local-agent-access — Agent 走本机接口 · offline-local — 纯离线本地数据 · stage-handoff-compact — 环节交接只传结果

**Open questions:** button-indicator-in-flow — 按钮和指示灯何时进清单
<!-- memory:map:end -->
