# 电气流程工具 — 文档地图

> 供 Agent/Claude/WorkBuddy 快速理解本项目文档结构。每行一个文档，说明用途和关键字段。

---

## 📖 核心项目文档（必读）

| 路径 | 类型 | 用途 |
|------|------|------|
| `Charter.md` | 宪章 | **必读第一份**。定义项目一句话、架构图、DoD、in/out边界、工程纪律。Agent必须服从其中的原则。 |
| `progress.md` | 进度追踪 | Phase1~Phase7状态、每个任务的验收记录、最近变更时间线。 |
| `docs/SCHEMA.md` | 数据契约 | **最关键文档**。JSON Schema v1.6 全量定义：project/devices/nodes/flow/alarm_tag/max_retry_count等所有字段语义、向后兼容规则、迁移指南。Agent必须据此推断IO/BOM/PLC逻辑。 |
| `docs/PHASE4-INTEGRATION.md` | Agent集成指南 | Phase 4选型推理的数据语义说明。逐字段解读executors[]/detections[]/function/io推导/bidirectional DO计数(connected components)/decision重试逻辑/alarm合并规则。Agent直接据此编写选型Prompt。 |
| `docs/PHASE4_IO_BOM_SPEC.md` | 要料引擎 | 器件库适配器、外置规则包、待判断项、硬校验、HTTP API 与 CLI。 |
| `docs/AGENT_ACCESS.md` | Agent 接入 | 软件内启动要料、把当前环节任务交给 Agent、API/MCP、上下文窗口、主动接入、环节规则和交接。 |
| `docs/TECH_STACK.md` | 技术栈 | Python Flask + SQLite + Vanilla JS + SVG Canvas 的完整技术栈定义。 |
| `docs/DATABASE.md` | 数据库设计 | SQLite 存储结构，data/*.json文件读写规则。 |

## 🤖 Agent/协作配置（可选参考）

| 路径 | 类型 | 用途 |
|------|------|------|
| `AGENTS.md` | 用户画像 | 电气工程师背景、工作习惯、HMI标签规则、设备参数偏好。 |
| `WORKBUDDY.md` | 协作协议 | WorkBuddy多Agent编排规范。 |
| `TASK_DAEMON.md` | Daemon配置 | Task守护进程启动与监听规则。 |
| `docs/AGENT_ARCHITECTURE.md` | Agent架构 | 多Agent系统整体架构设计。要料接入的落地接口见 `docs/AGENT_ACCESS.md`。 |
| `docs/task-protocol.md` | 任务协议 | Agent间任务传递的协议格式。 |
| `.handshake-protocol.md` | 交接协议 | Claude↔WorkBuddy交接时的握手协议。 |
| `HANDOFF-GIVE-CLAUDE.md` / `HANDOFF-GIVE-CLAUDE-2026-10-12.md` | 交接文档 | WorkBuddy→Claude的任务交接记录（含T014-T021落地细节）。 |
| `MANAGER-ADJUSTMENTS.md` | 管理层调整 | 托管业务相关的管理调整记录。 |
| `COLLABORATION-ISSUES.md` | 协作问题日志 | 已知协作中的问题和解决方案。 |

## 📋 任务管理

| 路径 | 内容 |
|------|------|
| `tasks/README.md` | 任务管理机制说明 |
| `tasks/active/` | 活跃任务描述（已完成Phase 3基础搭建的各Task） |
| `tasks/done/` | 已完成任务验收记录（task-phase3-*_done.json） |

## 📊 运行时数据

| 路径 | 内容 |
|------|------|
| `data/nodes.json` | **23节点取袋机真实流程图**（Schema v1.6）。包含step/decision/merge/end类型，alarm_notice/alarm_output功能角色。N5/N10/N18同气缸关联，N6/N22同阀关联。 |
| `data/devices.json` | 器件库（初始为空数组）。 |
| `data/exported/` | 导出目录（临时）。 |

## 🔑 Agent 快速查询

**如果我要做：** | **应该读哪个文件？**
---|---
"帮我分析这个流程图的器件需求" | `docs/SCHEMA.md` + `docs/PHASE4-INTEGRATION.md` + `data/nodes.json`
"怎么启动要料并让 Agent 接入" | `docs/AGENT_ACCESS.md`
"怎么统计DI/DO数量" | `PHASE4-INTEGRATION.md` §3.1 + §3.3（同一台设备只算一次）+ §3.6（勾选加总）
"max_retry_count怎么生成PLC代码" | `PHASE4-INTEGRATION.md` §3.4
"alarm_tag怎么合并报警" | `PHASE4-INTEGRATION.md` §3.5
"执行机构怎么关联成同一台" | `PHASE4-INTEGRATION.md` §3.3（连通分量，不限气缸/阀）
"新增一个信号角色" | `SCHEMA.md` §2（enum列表）+ 迁移规则
"这个项目在做什么" | `Charter.md` 一句话定义 + 架构部分
