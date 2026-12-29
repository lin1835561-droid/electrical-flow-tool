# 电气流程工具 — Agent架构设计

> 建立于: 2026-10-05
> 说明：定义程序与LLM Agent的协作模式、权限边界、编排逻辑
> 2026-12-18：要料环节的落地接入改为本机 HTTP / MCP，见文末「要料接入」和 `docs/AGENT_ACCESS.md`。上文 OpenAI / Ollama 示例是早期设想，当前实现不调用云端模型接口。

---

## 核心原则

### 程序是调度器 + 守卫，Agent是计算器

```
┌───────────────────────────────┐    ┌──────────────────────────────┐
│         程序（确定式）            │    │          Agent（非确定）       │
│                               │    │                              │
│ ▶ 知道当前在哪个阶段             │    │ ▶ 只知道当前任务的具体问题      │
│ ▶ 决定该启动哪个Agent           │    │ ▶ 基于规则和知识做推理判断      │
│ ▶ 决定Agent能看到什么信息        │    │ ▶ 自主决定怎么做               │
│ ▶ 决定Agent能调用哪些工具        │    │ ▶ 产出结构化结果供程序消费      │
│ ▶ 校验Agent的输出格式合法性      │    │                              │
│ ▶ 拿到产出后执行落地动作（写文件） │    │ ❌ 不能决定启动哪个阶段         │
│                               │    │ ❌ 不能访问它不该看的字段        │
│ ❌ 不代替Agent做决策             │    │ ❌ 不能越权操作其他阶段的工具     │
│ ❌ 不硬编码推理逻辑              │    │ ❌ 不能擅自写文件                │
└───────────────────────────────┘    └──────────────────────────────┘
```

### 规则总结

**程序决定的（固定不变的）**：
- 阶段顺序和跳转条件
- Agent可用的Tool列表
- Agent可见的JSON字段子集
- System Prompt中的规则约束
- 输出的JSON Schema校验

**Agent决定的（推理空间内的）**：
- 如何匹配元器件型号
- 如何排列IO地址
- 如何选择电路画法
- 如何组织PLC代码结构
- 如何设计HMI页面布局

---

## 数据流转架构

```
用户操作 ─→ 流程图编辑器(程序) ─→ JSON (核心契约)
                                     │
                              ┌──────┴──────┐
                              ▼             ▼
                    ┌─────────────┐ ┌─────────────┐
                    │ 程序: 校验   │ │ 程序: 决定   │
                    │ JSON合法吗？ │ │ 启动Agent N  │
                    │ 字段完整吗？ │ └──────┬──────┘
                    └──────┬──────┘        │
                           │                ▼
                           │        POST /api/agent/run/{agent_id}
                           │        { json_context, tools_enabled }
                           │                │
                           │        ┌───────┴──────────────────┐
                           │        │ Agent运行时拼装            │
                           │        │                          │
                           │        │ System Prompt (规则)     │
                           │        │ Knowledge Base (检索注入) │
                           │        │ Tools (API端点映射)      │
                           │        │ User Message (JSON输入)   │
                           │        └───────┬──────────────────┘
                           │                │
                           │        ┌───────┴──────────────────┐
                           │        │ LLM推理循环               │
                           │        │ (多轮tool_call直到输出完成) │
                           │        └───────┬──────────────────┘
                           │                │
                           │        Agent产出: 结构化JSON
                           │                │
                           │        ┌───────┴───────────────┐
                           │        │ 程序: 校验输出         │
                           │        │ pydantic schema验证    │
                           │        │ 不合法 → 返回失败重算   │
                           │        │ 合法 → 回写主JSON       │
                           │        └───────┬───────────────┘
                           │                │
                   ┌───────┴───────┐        │
                   ▼               ▼        ▼
           [Agent 1]     [Agent 2]     [Agent 3]...[Agent 4]
              ↓              ↓              ↓
           BOM表         DXF文件       PLC代码       HMI工程
           IO分配表      (程序写入)     (程序写入)    (程序写入)
```

---

## 每个阶段的程序-Agents协作

### Stage 1: 建模阶段（纯程序）

| 项目 | 说明 |
|------|------|
| **运行主体** | 前端编辑器HTML/CSS/JS + Flask CRUD API |
| **Agent参与** | 无 |
| **程序职责** | 拖拽节点/连线管理、属性编辑、JSON实时维护、SVG预览 |
| **输出** | 完整SFC JSON（nodes + manual_additions） |

### Stage 2: 选型+IO分配（Agent 1）

| 项目 | 程序负责 | Agent 1负责 |
|------|---------|-------------|
| **前序处理** | 校验JSON完整性、提取executor/detection子集作为输入 | 读取子集 |
| **规则来源** | 加载 rules/selection_rules.md 到System Prompt | 应用规则 |
| **可用工具** | query_parts_db, match_sensor, count_io_requirements, validate_plc_capacity, generate_bom, cache_result | 按需调用 |
| **检索范围** | 限定为 Part库 + cache.db，不暴露文件系统其他路径 | RAG查询 |
| **输出校验** | pydantic验证io_assignments和bom_summary格式 | 输出标准JSON |
| **产出落地** | 将结果merge回主JSON | 只产数据不写文件 |

### Stage 3: 画图推理（Agent 2）

| 项目 | 程序负责 | Agent 2负责 |
|------|---------|-------------|
| **前序处理** | 将增强JSON（含IO分配表）作为输入 | 读取完整上下文 |
| **规则来源** | 加载 rules/drawing_standards.md + few-shot模板 | 应用国标和企业规范 |
| **可用工具** | get_symbol_library, calculate_layout, check_wiring_validity, auto_route_wires | 按需调用 |
| **检索范围** | 限定为历史图纸库 + 符号模板库 | RAG查询 |
| **输出校验** | pydantic验证drawing_instructions格式 | 输出标准JSON |
| **产出落地** | 接收drawing_instructions → 调用ezdxf写DXF文件 | 只做决定不碰文件 |

### Stage 4: 编程推理（Agent 3）

| 项目 | 程序负责 | Agent 3负责 |
|------|---------|-------------|
| **前序处理** | 提供PLC系列信息 + IO分配表 + SFC状态机 | 读取相关字段 |
| **规则来源** | 加载 rules/plc_code_standards.md（按品牌区分） | 选择对应编码风格 |
| **可用工具** | get_plc_template, build_state_machine, gen_error_handling, assign_variable_names | 按需调用 |
| **检索范围** | PLC编码规范文档 + code_snippets缓存表 | RAG查询 |
| **输出校验** | pydantic验证plc_code_frame格式 | 输出标准JSON |
| **产出落地** | 根据code_frame生成源文件并保存 | 只做决定不写代码 |

### Stage 5: HMI推理（Agent 4）

| 项目 | 程序负责 | Agent 4负责 |
|------|---------|-------------|
| **前序处理** | 提取信号清单和操作流程作为输入 | 读取信号+流程 |
| **规则来源** | 加载 rules/hmi_design_guidelines.md | 应用界面设计规范 |
| **可用工具** | categorize_signals, suggest_page_layout, map_signal_to_widget | 按需调用 |
| **检索范围** | hmi_templates缓存表 + 通用分类规则 | RAG查询 |
| **输出校验** | pydantic验证hmi_design格式 | 输出标准JSON |
| **产出落地** | 根据design生成HMI工程文件或导出配置 | 只做决定不生成文件 |

---

## Tool权限模型

每个Agent的工具权限由程序在调用时声明，Agent无权自行扩展。

```
Agent 1: [✓query_parts_db, ✓match_sensor, ✓count_io, ✓validate_plc, ✓generate_bom, ✓cache_result, ✗write_file, ✗render_dxf]
Agent 2: [✗query_parts_db, ✗match_sensor, ✗count_io, ✗validate_plc, ✗generate_bom, ✗cache_result, ✓get_symbols, ✓calculate_layout, ✓check_wiring, ✓auto_route, ✓render_to_dxf]
Agent 3: [✗query_parts_db, ✗match_sensor, ✓get_template, ✓build_state_machine, ✓gen_error_handling, ✓assign_vars, ✓write_code_file]
Agent 4: [✗query_parts_db, ✓categorize_signals, ✓suggest_layout, ✓map_to_widget, ✓export_config]
```

符号说明：✓ = 程序赋予权限，✗ = 不在权限范围内

**权限变更规则**：只有程序能增减工具的权限。Agent运行时无法通过任何方式获取未声明的工具。

---

## Agent基类实现框架

```python
from openai import OpenAI
import json
from pydantic import BaseModel, ValidationError
from typing import Dict, Any, List, Optional
import datetime


class ElectricalAgent:
    """所有Agent的基类 — 封装RAG检索、LLM调用、工具执行"""
    
    def __init__(self, agent_id: str, llm_client: OpenAI, tool_registry: Dict[str, callable]):
        self.agent_id = agent_id
        self.llm_client = llm_client
        self.tool_registry = tool_registry
    
    async def run(self, json_context: dict, tools_enabled: Optional[List[str]] = None) -> dict:
        """统一推理入口"""
        
        # === 程序决定部分 ===
        system_prompt = self._load_system_prompt()
        kb_context = await self.rag_search(json_context)
        if kb_context:
            system_prompt += f"\n\n[补充知识]\n{kb_context}"
        
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(json_context, ensure_ascii=False)}
        ]
        
        active_tools = self._filter_tools(tools_enabled or [])
        
        # === Agent决定部分 ===
        # LLM推理循环（tool_calls多轮直到完成）
        while True:
            response = self.llm_client.chat.completions.create(
                model="qwen2.5-72b-instruct",
                messages=messages,
                tools=active_tools,
                tool_choice="auto",
                temperature=0.2,
                max_tokens=4096
            )
            
            choice = response.choices[0]
            
            if choice.finish_reason == "stop":
                # Agent直接输出了最终答案
                break
            
            elif choice.finish_reason == "tool_calls":
                # Agent调用了工具，程序执行后继续对话
                message = choice.message
                messages.append(message)
                
                for tc in message.tool_calls:
                    fn_name = tc.function.name
                    fn_args = json.loads(tc.function.arguments)
                    
                    result = await self._execute_tool(fn_name, fn_args)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result, ensure_ascii=False)
                    })
            
            else:
                raise RuntimeError(f"Unexpected finish_reason: {choice.finish_reason}")
        
        # === 程序决定部分 ===
        output_text = response.choices[0].message.content
        return self._parse_output(output_text)
    
    def _load_system_prompt(self) -> str:
        """加载该Agent的规则文件"""
        prompt_path = f"agents/prompts/{self.agent_id}.md"
        return read_file(prompt_path)
    
    def _filter_tools(self, tool_names: List[str]) -> List[dict]:
        """按白名单过滤工具，只暴露声明的能力"""
        return [
            self.tool_registry[name]
            for name in tool_names
            if name in self.tool_registry
        ]
    
    async def _execute_tool(self, name: str, args: dict) -> dict:
        """工具执行 — 在Flask后端安全执行"""
        func = self.tool_registry.get(name)
        if not func:
            return {"error": f"Tool '{name}' not found"}
        
        try:
            result = await func(**args)
            return result
        except Exception as e:
            return {"error": str(e)}
    
    async def rag_search(self, json_context: dict) -> str:
        """RAG检索 — 从JSON提取关键词，查询知识库"""
        keywords = extract_keywords(json_context)
        
        results = []
        
        # 先查cache.db
        cache_hits = _db_cache_query(keywords)
        results.extend(cache_hits)
        
        # 再查文件系统（受限路径内）
        if not results:
            file_hits = _file_system_search(keywords, allowed_roots=self._allowed_knowledge_roots())
            results.extend(file_hits)
        
        return "\n\n".join([r["summary"] for r in results[:5]])  # 最多5条
    
    @staticmethod
    def _allowed_knowledge_roots() -> List[str]:
        """程序设定的知识库访问范围 — Agent不能超出此目录"""
        return [
            os.path.join(os.getenv("PARTS_LIB_PATH", "/opt/parts-lib"), ""),
            os.path.join(os.getenv("KNOWLEDGE_BASE_ROOT", "/opt/kb/reference/"), "")
        ]
    
    @staticmethod
    def _parse_output(text: str) -> dict:
        """解析Agent输出 — 尝试从Markdown中提取JSON"""
        # 去除可能的markdown代码块标记
        if text.startswith("```json"):
            text = text[7:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
        return json.loads(text)
```

---

## 调用时序图

```
用户                Flask后端              Agent基类                 LLM API              Parts/Cache DB
 │                     │                      │                       │                      │
 │  ──提交SFC JSON──►  │                      │                       │                      │
 │                     │  ──validate JSON──►   │                       │                      │
 │                     │  ──extract context──► │                       │                      │
 │                     │                      │  ──load system_prompt │                      │
 │                     │                      │  ──rag_search───────►  │  ──cache/query────►  │
 │                     │                      │                       │  ◄──results────────  │
 │                     │                      │◄──kb_summary────────  │                      │
 │                     │                      │                       │                      │
 │                     │  ──chat.completions─►  │                       │                      │
 │                     │                      │                       │  ──prompt+tools────►   │
 │                     │                      │                       │  ◄──response────────   │
 │                     │                      │◄──finish_reason=======  │                      │
 │                     │                      │                       │                      │
 │                     │   (如果是tool_call)    │  ──execute_tool────►  │                      │
 │                     │                      │                       │                      │
 │                     │                      │  ◄──tool_result─────── │                      │
 │                     │                      │  ──continue_loop────►   │                      │
 │                     │                      │                       │                      │
 │                     │                      │                       │  ──final_response──►   │
 │                     │                      │◄──text_output=========  │                      │
 │                     │  ──parse_output────►  │                       │                      │
 │                     │  ──pydantic_validate─ │                       │                      │
 │                     │   (不合法 → retry)     │                       │                      │
 │                     │  ──merge_to_json────  │                       │                      │
 │                     │  ──trigger_next_phase │                       │                      │
 │◄──Phase完成/NEXT──  │                       │                       │                      │
```

---

## 要料接入（2026-12-18 落地）

当前要料闭环不内置某一个大模型。程序提供本机 HTTP 和 MCP。工程师在软件里点「开始要料」时，系统写出当前环节任务；若选了能接收任务的本机 Agent，就把任务交给它。系统窗口用短句显示现在做到哪一步、这一步要做什么、还差哪一步。完整任务资料留给 Agent。查找本机程序时看命令路径、开始菜单快捷方式、npm 全局目录和常见安装位置。没找到就说明没找到。Codex 调用失败时显示命令返回的原文，不改用户的 Codex 配置。Agent 也可以自己 `attach`，立刻拿到当前环节、规则、流程图、器件库位置和上一环节交接。上下文窗口、两种接法、主动接入和环节交接见 `docs/AGENT_ACCESS.md`。

程序仍负责打底、硬校验和导出。Agent 负责初看、补判断和终审。进入下一环节开新对话，只交接已确认决定、清单、IO、结果位置和未解决问题。
