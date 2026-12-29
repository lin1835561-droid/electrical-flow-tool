# 电气流程工具 — Agent 宪法

> 本文件是AI在本项目中的行为准则。每次进入项目前必须先读此文件。

---

## 铁律（不可违反）

### 1. 架构优先原则
- **禁止**一上来就写代码
- ✅ 先出可审核方案（结构+数据模型+模块边界），用户确认后执行
- ✅ 每个改动必须回看 Charter.md 第一条，不偏离定义
- ❌ 不允许为当前功能引入额外依赖库（简单性门禁）

### 2. 本地优先原则
- ✅ 所有数据本地存储（JSON/SQLite文件）
- ❌ 禁止接入任何网络服务/SaaS/云端API
- ❌ 禁止设计账号系统/认证机制/多人协作
- ✅ 工具必须是纯离线可用的桌面应用

### 3. Git 工作流（强制）
- ❌ 禁止直接在 master/main 上 commit（没有任何例外）
- ❌ 禁止"先commit再补说明"
- ✅ `git checkout -b <phase>/<任务名>` → 改代码 → 验证 → commit → push
- ✅ 阶段提交：完成一个Phase后，先说明改动+验证通过，再commit

### 4. 阶段提交（Stage Commit）
- 每完成一个明确阶段，提交前必须做三件事（顺序不可颠倒）：
  1. **说明改动**：列出本次实际改了哪些文件、改了什么
  2. **验证通过**：明确验证方式与结果，未验证不得提交
  3. **再提交**：commit message含改动摘要+验证结论
- 大改前先提交一个存档点（后悔药）；改乱了回退

### 5. 反虚荣原则
- ❌ 禁止"为了看起来高级"引入新技术
- ❌ 禁止"以后可能需要"而提前实现
- ✅ MVP只做一件事：引导采集 + 结构化输出
- ✅ 图不好看没关系，功能正确最重要

---

## 数据原则

### 6. Part数据库是唯一真相
- ✅ 气缸型号↔检测开关的关系**只能来自企业内部档案库**
- ❌ AI绝不编造任何元器件型号和规格
- ⚠️ 初始开发可用示例数据，但真实部署前必须替换为企业实际数据

### 7. JSON Schema 是核心契约
- ✅ 导出的JSON数据表是整个项目的"心脏"——下游所有Agent都依赖它
- ✅ 在写业务逻辑之前，必须先定义并固化JSON schema
- ❌ 一旦schema确定，新增字段需说明影响范围

---

## 验收原则

### 8. 无验收不说完成
- 每个功能完成前必须有可检查的验证结果
- ❌ 禁止"我觉得做完了"就算完成
- ✅ 验证手段：手动打开测试 / 导出验证 / 下游脚本读取验证

### 9. 验收规则写法
- 公式：`在【什么条件】下，做【什么动作】，应该出现【什么结果】`
- ✅ 可检查："选择气缸型号CDQ2B32-20D后，BOM面板自动显示SZY5-S1数量+1"
- ❌ 不可检查："用户体验好"

---

## 沟通原则

### 10. 不确定就问
- 遇到机械领域的术语/流程不确定，先问用户
- 涉及企业数据的结构，用占位符标注而非假设
- ❌ 禁止猜测/编造业务流程

---

## 文件索引

| 文件 | 说明 |
|------|------|
| `Charter.md` | **项目宪章（事实定义）** |
| `AGENTS.md` | **本文件（Agent行为准则）** |
| `docs/TECH_STACK.md` | 技术栈确认 |
| `docs/SCHEMA.md` | JSON数据结构定义 |
| `docs/DATABASE.md` | Part数据库设计 |
| `docs/PHASE4_IO_BOM_SPEC.md` | 要料打底、待判断项、硬校验、API 与 CLI |
| `docs/AGENT_ACCESS.md` | 要料启动、任务交接、API/MCP 接入、上下文窗口和环节交接 |
| `core/parts_draft.py` | 按规则包和器件库打底要料清单 |
| `tools/parts_list.py` | 要料 `draft` / `check` / `export` 命令行 |
| `tools/agent_mcp.py` | 本机 MCP stdio 入口 |

---

> **心法**：宪法不是越长越好。短、硬、清楚。写禁止事项+验收标准，不写流水账。如果一条规则不需要写下来就能遵守，就不要写。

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
