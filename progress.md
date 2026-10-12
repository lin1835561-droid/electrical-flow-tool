# 电气流程工具 — 项目进度

## 当前状态

| Phase | 状态 | 说明 |
|-------|------|------|
| **Phase 1** | ✅ 已完成 | 项目宪章 + AGENTS.md |
| **Phase 2** | ✅ 已完成 | 技术栈 + JSON Schema v1.0 + Part库设计 |
| **Phase 3** | ✅ 已完成 | schema v1.6、23节点实跑验证；git已提交（feat/electrical-flow-tool-core）；拖拽/器件录入/连线/signal角色标注/alarm_tag报警合并/decision判断框/max_retry_count/relation_action_id(cylinder+valve)/复制/防抖落库全部打通 |
| **Phase 4** | ⏳ 待开始 | Agent选型推理（读取v1.6 JSON） |

---

## Phase 3 已完成任务

### Phase 3-001 ~ 006（基础搭建）

| 任务 | 验收 | 说明 |
|------|------|------|
| 001-flask-skeleton | ✅ | Flask骨架、config、入口 |
| 002-crud-api | ✅ | /api/nodes CRUD（5端点） |
| 003-canvas-drag | ✅ | SVG画布、拖拽创建/移动节点 |
| 004-connections | ✅ | "+"手柄连线模式 |
| 005-flow-panel | ✅ | 流程控制面板（去向/超时/fail_action） |
| 006-bom-export | ✅ | BOM预览面板 |

### Phase 3-update2（批量迭代）

| 任务 | 验收 | 说明 |
|------|------|------|
| update2-003-smart-panel | ✅ | 按function筛选录入区；DO/DI徽章；结构节点处理 |
| update2-003-executors-devices | ✅ | executor→executors[]数组化；新增devices[]器件库 |
| update2-004-role-ui-fix | ✅ | function切换confirm弹窗；actuator_output放开检测；测试脚本修正；R8连线双读过渡 |
| update2-005-entry-devices-offline | ✅ | entry_devices UI下线 |

---

## Phase 3 进行中 / 待处理

| 编号 | 内容 | 优先级 | 状态 |
|------|------|--------|------|
| **P0-Bug1** | 切换function旧数据残留→confirm弹窗 | 🔴 高 | ✅ 已完成（update2-004） |
| **P0-Bug3** | 测试脚本selector修错 | 🟡 中 | ✅ 已完成 |
| **P0-Bug4** | actuator_output支持检测元件 | 🟡 中 | ✅ 已完成 |
| **R8 Step 1** | deriveConnections双读过渡 | 🟡 中 | ✅ 已完成 |
| **R8 Step 2/3** | 停写outcomes[] | 🟢 低 | ⏳ 待议 |
| **T011** | 导出JSON文件按钮 | 🟢 低 | ⏳ 待执行 |
| **T012** | 验证saveProject()存储 | 🟢 低 | ⏳ 待验证 |
| **T013** | 清理气缸机械参数引用 | 🟢 低 | ⏳ 待执行 |
| **文档对齐** | SCHEMA/PHASE4文档vs代码不一致 | 🔴 高 | ⏳ 待修 |
| active目录清理 | 归档已完成任务的md | 🟢 低 | ⏳ 待做 |
| **T014** | 侧面板交互重构：关联动作→function→executor；decision 节点类型（菱形判断框）；flow.max_retry_count；merge 圆角矩形化；related_action_id 扩展至 valve（吸盘真空发生器）；decision "+" 手柄双出线 | 🟡 中 | ✅ 已完成（update2-012 重构 + update2-014 / T017 落地 decision 与形状） |
| **T018** | 阀(valve)可关联（RELATED_ACTION_TYPES）；「复制此块」按钮 + Ctrl+D；flow.alarm_tag 报警标识（schema v1.5） | 🟡 中 | ✅ 已完成（update2-015，自检 40/40） |
| **T019** | 修「改名/改类型/改备注刷新后被重置」（属性面板三字段改为自动落库）；报警标识框改为所有非结构节点常驻 + 「已用过的 ▾」下拉候选 + 互指提示；alarm_tag 语义澄清为「参考标签，不代表要配 DO 输出点」 | 🔴 高（用户实测踩坑） | ✅ 已完成（update2-016，自检 23/23） |
| **T020** | 新增信号角色 `alarm_notice`「报警提示（无 DO）」；报警候选池改为「标记即登记」（标了角色就进候选，未填取节点名兜底）；`flow.alarm_tag` 语义扩展为「报警内容」（中文句子合法）；修「切角色预填内容不落库」 | 🟡 中 | ✅ 已完成（update2-017，自检 21/21，schema v1.6） |
| **T021** | 右侧属性面板瘦身：① 删 3 个已无作用的保存按钮（属性面板「保存」/「保存流程」/「保存项目信息」）② 删「出线」标题 + 出线列表（连线统一走绿色「+ 连接节点」按钮）③ 删流程控制区「成功→下一个节点 / 失败→下一个节点」两个下拉（保留「失败动作」）④ 删两段常驻连线教学文案（「按住 + 手柄」「当前还没有出线」）；并修「点画布后焦点仍留在面板输入框 → Delete 被键盘处理器吞掉」 | 🟡 中 | ✅ 已完成（update2-018，自检 32/32） |

---

## 最近变更

- 2026-10-13: N14 decision节点配置完成（max_retry_count=3，on_fail_action=rollback）；Phase 3 代码首次提交至 feat/electrical-flow-tool-core 分支，PR已创建
- 2026-10-07: Playwright完整交互测试，发现Bug B1/B2/B3/C1-C5
- 2026-10-07: 用户确认entry_condition/entry_devices多余、actuator_output需支持检测、operator_action需恢复语义
- 2026-10-07: WorkBuddy完成Bug1 confirm弹窗、Bug4 detection支持、R8双读过渡（28/28自检通过）
- 2026-10-08: 用户实际绘制取袋机流程图，验证JSON可被Agent完整提取（拓扑/IO/器件清单/超时处理）
- 2026-10-08: 确认cylinder parameters为机械信息无需录入；确认devices[]用于标记复用关系而非型号库
- 2026-10-09: 确定侧面板交互重构方案：关联动作→function→executor 顺序；选择关联自动推导 type/control_mode/function；非 cylinder 禁止关联；切换 function 自动清空关联
- 2026-10-12: 确认 decision 节点类型（菱形判断框），用于压力检测重试等场景；flow.max_retry_count 上限计数超则报警；merge 改圆角矩形，decision 独占菱形；T014+T015 合并为一个大任务；related_action_id 扩展至 valve（吸盘真空发生器可关联正向/复位）
- 2026-10-xx: 修正 Agent 双向执行机构 DO 推断算法：从两两配对升级成分组连通（connected components），N5/N10/N18 同一气缸的多次动作算 1 DO
- 2026-10-12: WorkBuddy 交接完成（Phase 3 编辑器全部落地） — T014/T017→T021：侧面板关联驱动录入、decision 菱形判断框、flow.max_retry_count、merge 圆角矩形化、related_action_id 扩展至 valve、复制节点(Ctrl+D)、alarm_tag 报警合并、alarm_notice 角色(v1.6)、防抖落库修复(T019)、面板瘦身(T021)；真浏览器压测全覆盖(MD5未变)
- 2026-10-12: T017（update2-014）落地 —— decision 菱形 + max_retry_count 录入 + merge 圆角矩形 / branch 三角 + success 线改绿（#4caf50）；并修服务端并发写缺陷（RLock 串起读→改→写 + 临时文件 os.replace 原子替换），压测 320/320 全 200；project.json schema_version 1.1 → 1.4
- 2026-10-12: T018（update2-015）落地 —— ①关联白名单由 cylinder 放开到 cylinder + valve（用户 #6「取袋吸盘动作2S」正是 valve，此前被写死的白名单挡住）②新增「复制此块」（面板按钮 + Ctrl+D，内容照抄、出线与关联不带）③新增 flow.alarm_tag 报警标识：多个节点填同一个值 = 同一条报警；schema_version 1.4 → 1.5；真浏览器自检 40/40，data/nodes.json 与 devices.json 全程未变
- 2026-10-12: T019（update2-016）落地 —— 用户实测报「改了信息刷新后被重置」。根因：`bindProperties()` 里 **name / type / notes 只改内存不落库**，唯一写盘点是属性面板的「保存」按钮；而用户点的「保存项目信息」只存项目元信息（项目名/设备名/描述），与节点无关 → 三处改名全丢（隔离实例实测复现）。修：三处补 `debouncedSync` 自动落库。另一条：`alarm_tag` 输入框的显示条件（`function==='alarm_output' || 有值`）对真实数据失效 —— #9 / #21 的 function 是 `other`，框被藏住填不进去 → 导出 JSON 两处 tag 皆空，Agent 必然当成两条报警。改为**所有非结构节点常驻（标「可选」）**，并加「已用过的 ▾」下拉候选 + 互指提示（防手填打错字把一条报警拆成两条）。同时按用户口径明确：**alarm_tag 只是参考标签，不代表该节点要配 DO 输出点，不参与 IO 推导**（schema 注释 + SCHEMA.md §2.5 + PHASE4 §3.5 同步）。SCHEMA_VERSION 保持 1.5（无字段增删），未触碰 project.json；自检 23/23，实时 data/*.json md5 三个全未变
- 2026-10-12: T020（update2-017）落地 —— 用户报「报警标识选不到已做过的报警」，提议加一个不占 DO 的报警角色。① 新增信号角色 **`alarm_notice`「报警提示（无 DO）」**：与 `alarm_output` 只差 IO（一个占 DO、一个不占），io-badge 新增第四档「提示」灰色样式；② **候选池改为「标记即登记」** —— 新增 `alarmContentOf()`，`alarm_tag` 非空取值、为空且角色是 `alarm_notice` 时取节点名兜底，解决「首个报警块不填 → 后面的块下拉永远为空」；③ 切到 `alarm_notice` 且内容为空时**自动预填节点名**（可改）→ 同源副本天然同名、自动同一条报警；④ **关键修复**：角色 change handler 在切到 `alarm_notice` 时改走 `syncNodeAll()` —— `debouncedSync` 的 PUT 载荷**不含 flow**，预填的 `alarm_tag` 落不了盘（首轮自检 D1/D3/E4 三项失败即此因）；⑤ `flow.alarm_tag` 语义扩展为「报警内容」（字段名不变，中文句子合法）；⑥ 用户授权清空 `#21` 手打的「取袋气缸」（改前备份、改后逐字段 diff 校验仅此一处变化）。schema_version 1.5 → 1.6；自检 21/21；devices.json 与其余 17 个节点未变
- 2026-10-12: T021（update2-018）落地 —— 用户诉求「右侧信息过多」。**先核对后动刀**：三个保存按钮其实**全都已经不需要**（name/type/notes 与 executors/detections 走 `debouncedSync`；flow 全字段走 `debouncedFlowSync`；项目三字段走 `bindProjectInfo` 800ms 防抖）→ 删按钮 + 删死函数 `saveNode()` / `saveFlow()` + 删对应 CSS（`saveProject()` 保留，防抖仍在调用）。再按用户指定：**保留绿色「+ 连接节点」按钮**，删「出线」标题与出线列表（连线由该按钮一次连完成功/失败两类）、删流程控制区两个去向下拉（数据仍写 `flow.on_success_next_step` / `on_fail_next_step` + `outcomes[]`，只是不再从面板改）、删两段常驻连线教学文案 → 连带清理死代码 `refreshConnectionsList()` / `upsertOutcome()` 与死 CSS。**自检时揪出真 bug**：`bindCanvas` 的 mousedown 分支调了 `evt.preventDefault()` → **阻止焦点转移**，用户上一笔刚在面板输入框打过字时，点画布上的线/节点后焦点仍留在 input，而 `bindKeyboard()` 开头「焦点在 input/textarea/select 就直接 return」→ **Delete / Ctrl+D 被无声吞掉**。出线列表还在时有列表按钮兜底所以从没人发现；列表移除后画布删线成了唯一入口，必须先修 → 新增 `blurPanelInput()`，点画布时把焦点从面板输入控件上移开。真浏览器自检 **32/32**（含 E4b/F0 两条焦点回归断言）；实时 `data/*.json` md5 全程未变
