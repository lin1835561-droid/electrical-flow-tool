# 电气流程工具 — 技术栈确认

> 建立于: 2026-09-16
> 依据：`Charter.md`（项目定义）+ vibe coding "确定技术栈"系列方法论

---

## 产品形态判定

**桌面软件（Windows exe）** — 不是网站、不是小程序、不是API服务。

理由：
- 目标用户是机械设计人员，需要"双击打开就能用"
- 纯本地运行，不能依赖网络/服务器
- 企业环境电脑可能无管理员权限装东西（exe免安装最好）

---

## 技术栈决策

### 最终推荐方案：Flask + Web前端 + PyInstaller

| 层级 | 选择 | 理由 |
|------|------|------|
| **框架** | Python Flask | YFB已有Python经验；轻量；无需编译环境 |
| **前端** | 原生HTML/CSS/JS（无框架） | MVP不需要Vue/React的复杂度；原生最快迭代 |
| **数据库** | SQLite（通过 `sqlite3` stdlib） | 内建、零配置、文件级、可导出 |
| **流程图** | 自定义SVG渲染 | 轻量可控；Mermaid太重且定制差 |
| **打包** | PyInstaller → 单exe | 一个exe搞定；比Electron壳更简单 |

### 为什么选这套

1. **Flask是YFB熟悉的语言** — 不用学新语言写后端逻辑
2. **Web前端最灵活** — 表单交互、动态DOM操作天然适合HTML/JS
3. **MVP阶段只做一件事** — 引导式表单 + 实时预览 + 导出，不需要重型框架
4. **PyInstaller包小** — Flask不需要React/Vite编译链

### 关键取舍

| 选项 | 选了 | 没选 | 原因 |
|------|------|------|------|
| Flask（轻量） | Electron（重型） | 没必要跨进程通信开销 |
| 原生HTML/JS | React/Vue | 学习曲线>开发效率提升 |
| SQLite | MySQL/PostgreSQL | 零部署，文件即数据库 |
| PyInstaller | Tauri/Rust | 不需要Rust生态 |
| 自定义SVG | D3/Mermaid | 定制性更强，维护更可控 |

### 不选的说明

- ❌ **Electron**：需要Node.js环境，打包大，启动慢。这个工具太轻，不值得。
- ❌ **React/Vue**：项目规模不需要SPA框架，原生DOM操作足够了。
- ❌ **D3.js**：画复杂图表的工具，我们只需要简单的流程图节点+连线。
- ❌ **MySQL/PG**：单机SQLite就够了，升级成本为零。
- ❌ **Tauri**：需要Rust编译链，对YFB来说过重。

---

## 项目结构约定

```
D:\Projects\electrical-flow-tool\
├── Charter.md           # 项目宪章（事实定义）
├── AGENTS.md            # Agent宪法（行为准则）
├── TECH_STACK.md        # 本文件（技术路线）
├── app.py               # Flask入口
├── config.py            # 配置常量
├── database.py          # Part数据库操作层（CRUD）
├── schemas.py           # JSON Schema定义 + 导出逻辑
├── templates/           # HTML模板（Jinja2）
│   └── index.html       # 主界面（唯一页面）
├── static/              # 静态资源
│   ├── css/style.css    # 样式表
│   ├── js/app.js        # 前端逻辑（表单+流程图+BOM）
│   └── js/svg-render.js # SVG流程图渲染器
├── data/                # 运行时数据
│   ├── parts.db         # SQLite Part数据库
│   └── exported/        # 导出的JSON/HTML文件
├── docs/                # 设计文档
│   ├── SCHEMA.md        # 数据结构定义
│   └── DATABASE.md      # Part数据库设计
└── .gitignore           # Git忽略规则
```

---

## 风险评估

| 风险 | 缓解 |
|------|------|
| Flask本地服务被杀毒软件拦截 | PyInstaller打包时加签名或白名单文档 |
| PyInstaller打包体积大 | 最小化依赖，仅Flask+sqlite3（内置） |
| 原生JS交互复杂度高 | MVP先用简单DOM API，复杂度上来了再抽象 |
| 流程图渲染不如专业工具好看 | MVP够用就行，验证流程正确优先 |

---

## 技术栈锁定

**一旦确认，后续AI不得在未经用户同意的情况下引入新技术。**

如果某个技术确实不合适，需说明：
- 当前问题是什么
- 替代方案相比它的优势
- 迁移成本

---

> 一句话心法：技术栈不是越高级越好，是让项目结构清楚、边界清楚、后期能维护。
