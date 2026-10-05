# 电气流程工具 — 技术栈确认

> 建立于: 2026-09-16
> 版本: v0.3（修正 — 程序+LLM Agent混合架构，2026-10-05）
> 依据：`Charter.md`（项目定义）+ vibe coding "确定技术栈"系列方法论

---

## 产品形态判定

**桌面软件（Windows exe）** — 不是网站、不是小程序、不是API服务。

理由：
- 目标用户是机械设计人员，需要"双击打开就能用"
- 纯本地运行，不能依赖网络/服务器
- 企业环境电脑可能无管理员权限装东西（exe免安装最好）

---

## 系统架构：程序 + LLM Agent 混合

```
┌──────────────────────────────────────────────┐
│           Windows exe (PyInstaller)            │
│                                              │
│  ┌─────────────────────────────┐             │
│  │         前端层                │             │
│  │   流程图编辑器 (HTML/CSS/JS)  │  ← 程序    │
│  │   SVG渲染 / 属性面板          │             │
│  └─────────────────────────────┘             │
│                      ↓ JSON                  │
│  ┌─────────────────────────────┐             │
│  │         后端层 (Flask API)    │  ← 程序    │
│  │   - 节点CRUD                 │             │
│  │   - JSON存储/导出            │             │
│  │   - DXF渲染器                │             │
│  │   - PLC代码生成器            │             │
│  │   - HMI导出器                │             │
│  └──────────┬──────────────────┘             │
│              │                                 │
│        ┌─────┴─────┐                          │
│        │ JSON Core │ ← 唯一数据源               │
│        └─────┬─────┘                          │
│   ┌──────────┼──────────┬──────────┐          │
│   ▼          ▼          ▼          ▼          │
│ ┌───┐      ┌───┐      ┌───┐      ┌───┐       │
│ │A1 │ → DXF│ │A3 │→代码│ │A4 │→HMI│         │
│ │选型│      │画图│      │编程│      │界面│       │
│ └───┘      └───┘      └───┘      └───┘       │
│   ▲          ▲          ▲          ▲          │
│   └──────────┴──────────┴──────────┘          │
│              LLM推理层(本地模型)                  │
│          Ollama / OpenAI兼容API                 │
│                                                │
│  ┌─────────────────────────────────┐          │
│  │       SQLite 数据库层              │          │
│  │   parts.db | cache.db | session │          │
│  └─────────────────────────────────┘          │
└──────────────────────────────────────────────┘
```

---

## 技术栈决策

| 层级 | 选择 | 理由 |
|------|------|------|
| **运行时框架** | Python Flask | YFB已有Python经验；轻量 |
| **打包方式** | PyInstaller → 单exe | 一个exe搞定 |
| **前端** | 原生HTML/CSS/JS | MVP最快迭代，不需要React/Vue |
| **流程图渲染** | 自定义SVG（DOM操作） | 轻量可控，比D3/Mermaid简单 |
| **DXF输出** | ezdxf | Python库，写工业标准DXF格式 |
| **数据库** | SQLite (sqlite3 stdlib) | 内建零配置 |
| **LLM运行时** | Ollama（本地推理） | 纯本地离线，支持OpenAI兼容API |
| **Agent框架** | OpenAI Python SDK（调用Ollama端点） | 不需要复杂编排，直接调API即可 |
| **知识库检索** | 本地文件 + SQLite向量表 | RAG基础：按关键字/语义检索技术资料 |

### 为什么选这套

1. **Flask是YFB熟悉的语言** — 不用学新语言
2. **Ollama本地运行** — 不依赖外部API，满足离线要求
3. **OpenAI兼容SDK** — 接口统一，后续换模型只需改endpoint
4. **原生JS** — MVP阶段只做一件事，不需要SPA框架
5. **ezdxf** — 电气图纸标准格式，Python生态成熟方案

### 关键取舍

| 维度 | 选了 | 没选 | 原因 |
|------|------|------|------|
| Flask | Electron | 无需跨进程通信开销 |
| 原生HTML/JS | React/Vue | 学习曲线>开发效率提升 |
| SQLite | MySQL/PostgreSQL | 单机零部署 |
| Ollama | 云端LLM API | 纯本地离线硬性要求 |
| OpenAI SDK | LangChain/LangGraph | V1只有4个Agent，不需要重型编排框架 |
| ezdxf | AutoCAD互操作(COM) | 不需要Windows COM依赖 |
| PyInstaller | Docker/虚拟机 | 最终用户不想装任何东西 |

---

## 每个Agent的技术实现方案

### Agent 1 选型推理

```
输入: SFC JSON片段（steps[].executor + steps[].detection）
系统Prompt: 选型规则文档（PLC型号规格表、元器件匹配原则）
工具:
  - query_parts_db(bore, stroke)     # 查气缸型号
  - match_sensor(model)              # 气缸↔传感器映射
  - count_io_signals(json)           # 统计DI/DO/DI数量
  - validate_plc_capacity(plc_model, di_count, do_count, axis_count)
  - generate_bom(steps)              # 汇总BOM清单
输出: 增强JSON（含io_assignments + bom_summary）
```

**规则来源**：PLC手册（点数规则）、企业选型规范（匹配原则）、Part数据库（型号规格）
**记忆管理**：选型结果写入cache.db，下次遇到相同型号直接用缓存
**技能调用**：通过Flask后端API暴露工具函数

### Agent 2 画图推理

```
输入: 增强JSON + IO分配表
系统Prompt: 电气绘图规范（GB/IEC标准符号、企业习惯画法）
工具:
  - get_symbol_template(component_type, wiring_config)
  - layout_components(nodes, io_map)
  - draw_wiring(start_node, end_node)
输出: 绘图指令列表（坐标+连线+符号ID）
→ 程序接收后调用ezdxf写入.dxf文件
```

**规则来源**：国家标准电气符号库、历史电气图纸（用于few-shot提示）
**记忆管理**：积累常见电路模块的画法模板
**技能调用**：画图指令由程序执行，Agent只负责"决定怎么画"

### Agent 3 编程推理

```
输入: 增强JSON + SFC状态机 + IO地址
系统Prompt: PLC编码规范（命名约定、结构模板、错误处理模式）
工具:
  - get_plc_family_template(family)  # 三菱/西门子/欧姆龙模板
  - build_state_machine(sfc_nodes)   # 从SFC构建状态机
  - gen_error_handling(outcomes[])   # 异常处理逻辑
输出: PLC源代码框架（.st/.sfc格式）
→ 程序接收后写入文件
```

**规则来源**：PLC编程规范、历史PLC程序、IEC 61131-3标准
**记忆管理**：积累的代码片段存入知识缓存
**技能调用**：生成代码后程序写入文件

### Agent 4 HMI推理

```
输入: 增强JSON + 信号清单 + 操作流程
系统Prompt: HMI设计规范（布局原则、配色规范、人机交互最佳实践）
工具:
  - categorize_signals(signals[])    # 信号分类（状态/报警/控制/监控）
  - suggest_layout(categories)       # 推荐页面布局
  - map_signal_to_control(signal, type) # 信号→控件映射
输出: HMI设计描述（页面结构+控件绑定）
→ 程序接收后生成HMI工程文件或导出JSON供第三方工具导入
```

**规则来源**：HMI设计指南、历史HMI工程
**记忆管理**：常见设备类型的HMI模板积累
**技能调用**：程序根据设计描述生成具体文件

---

## 项目结构约定

```
D:\Projects\electrical-flow-tool\
├── Charter.md             # 项目宪章
├── AGENTS.md              # 项目级Agent宪法
├── app.py                 # Flask入口
├── config.py              # 配置常量
├── core/                  # 核心数据契约
│   ├── schema.py          # JSON Schema定义
│   └── export.py          # JSON导出逻辑
├── editor/                # 流程图编辑器（程序）
│   ├── api.py             # 节点CRUD API
│   └── templates/
│       └── index.html     # 主界面
├── static/                # 静态资源
│   ├── css/style.css
│   └── js/
│       ├── editor.js      # 拖拽编辑逻辑
│       └── svg-render.js  # SVG流程图渲染
├── agents/                # LLM Agent（推理层）
│   ├── base.py            # Agent基类
│   ├── agent1_select.py   # 选型推理
│   ├── agent2_draw.py     # 画图推理
│   ├── agent3_code.py     # 编程推理
│   ├── agent4_hmi.py      # HMI推理
│   └── prompts/           # System Prompt模板
│       ├── select_rules.md
│       ├── drawing_rules.md
│       ├── code_rules.md
│       └── hmi_rules.md
├── tools/                 # Agent可调用的工具集
│   ├── part_db.py         # Part库查询
│   ├── io_calc.py         # IO地址计算
│   ├── bom_gen.py         # BOM汇总
│   ├── dxf_writer.py      # DXF写入
│   └── plc_gen.py         # PLC代码生成
├── memory/                # 记忆层（持久化）
│   ├── parts.db           # Part数据库
│   ├── cache.db           # 知识缓存（越用越快）
│   └── templates.db       # 电路/HMI模板库
├── data/                  # 运行时数据
│   └── exported/          # 导出的文件目录
├── docs/                  # 设计文档
│   ├── SCHEMA.md          # JSON数据结构
│   ├── DATABASE.md        # Part数据库设计
│   └── ARCHITECTURE.md    # 本文件（技术架构）
├── .gitignore
└── requirements.txt
```

---

## LLM调用架构

### 调用方式：直接API调用（不使用重型Agent框架）

V1只需要4个Agent，每个Agent是一个独立的推理任务。用OpenAI Python SDK直接调用Ollama端点，不需要LangChain/LangGraph的编排能力。

```python
# 伪代码示意
from openai import OpenAI

client = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama")

def run_agent(agent_name, context_json, prompt_file):
    """通用Agent推理入口"""
    system_prompt = read_file(f"agents/prompts/{prompt_file}")
    
    response = client.chat.completions.create(
        model="llama3.1",  # 或 qwen2.5、phi4 等本地模型
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(context_json, ensure_ascii=False)}
        ],
        temperature=0.2,  # 低温度保证一致性
        max_tokens=4096
    )
    
    return parse_agent_output(response.choices[0].message.content)
```

### 模型选择考量

| 模型 | 优点 | 缺点 | 适用场景 |
|------|------|------|---------|
| **qwen2.5-7b/instruct** | 中文能力强，对工业术语理解好 | 上下文窗口有限 | Agent 1/4（短文本推理） |
| **llama3.1-8b-instruct** | 结构化输出质量好 | 中文稍弱 | Agent 3（代码生成） |
| **qwen2.5-14b** | 综合能力最强 | 内存占用高 | 所有Agent统一使用 |

建议V1先用 `qwen2.5-14b` 一个模型覆盖全部Agent，降低复杂度。

---

## RAG知识库检索

Agent的知识来自本地文件（非训练数据），需要用RAG机制按需检索：

```
检索流程：
1. Agent收到JSON → 提取关键词（PLC型号、气缸类型、元件品牌）
2. 在SQLite knowledge_cache中搜索已知知识
3. 未命中 → 在本地文件系统（D:\OneDrive\飞的知识库\ + D:\电气元件库\）中检索
4. 检索结果摘要追加到System Prompt
5. Agent基于补充信息做推理
6. 新的有效知识回写cache.db
```

### 知识库路径挂载

```
knowledge_roots:
  - D:\电气元件库\           # Part库（厂商规格书、型号表）
  - D:\OneDrive\飞的知识库\学习\FDE\  # FDE学习资料
  - D:\OneDrive\飞的知识库\参考\电气设计\  # 电气设计规范
```

---

## 风险评估

| 风险 | 缓解 |
|------|------|
| Ollama本地推理速度慢 | 14b模型预期~30秒出结果，可加loading提示 |
| PyInstaller打包体积大 | 最小化依赖，仅Flask+sqlite3+ezdxf |
| 本地模型输出不稳定 | 低temperature + 严格System Prompt约束 |
| 知识库文件路径变更 | cache.db中存绝对路径，路径变了提示重新扫描 |
| 原生JS交互复杂度高 | MVP先用简单DOM API，复杂度上来了再抽象 |

---

## 技术栈锁定

**一旦确认，后续AI不得在未经用户同意的情况下引入新技术。**

如果某个技术确实不合适，需说明：
- 当前问题是什么
- 替代方案相比它的优势
- 迁移成本

> 一句话心法：技术栈不是越高级越好，是让项目结构清楚、边界清楚、后期能维护。
