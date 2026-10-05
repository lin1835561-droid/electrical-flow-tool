# Task: phase3-001 — Flask骨架与项目结构

## 基本信息

| 字段 | 内容 |
|------|------|
| **task_id** | `phase3-001` |
| **title** | Flask骨架与项目结构 |
| **status** | `READY_FOR_WORK` |
| **assigned_to** | WorkBuddy |
| **created_by** | Claude (Manager) |
| **created_at** | 2026-10-05 |
| **parent_task_sequence** | [任务序列](../task-sequence.md) |

## 目标

建立可运行的Flask基础框架。跑通整个项目的目录结构和后端入口。

## 需要读取的文件

| 文件 | 用途 |
|------|------|
| `D:\Projects\electrical-flow-tool\Charter.md` | 项目定义（了解技术栈要求） |
| `D:\Projects\electrical-flow-tool\docs\SCHEMA.md` | JSON Schema参考（知道核心契约长什么样） |
| `D:\Projects\electrical-flow-tool\docs\TECH_STACK.md` | 技术栈确认（Python/Flask/原生JS/SQLite/PYInstaller） |
| `D:\Projects\electrical-flow-tool\.gitignore` | 已有Git忽略规则（继承现有配置） |

## 产出物

以下文件必须存在于 `D:\Projects\electrical-flow-tool\` 根目录：

```
app.py                  # Flask入口（ping接口+模板路由）
config.py               # 配置常量（端口、数据库路径等）
core/
└── schema.py           # JSON Schema定义（读SCHEMA.md写入代码）
templates/
└── index.html          # 主页面占位（空白HTML，完整结构）
static/
├── css/style.css       # 空样式文件
└── js/
    ├── editor.js       # 前端逻辑（空函数占位）
    └── svg-render.js   # SVG渲染器（空函数占位）
requirements.txt        # 依赖列表（仅声明）
.gitignore              # 确保在列（不覆盖原有配置）
```

## 具体实现要求

### app.py（Flask入口）

必须包含：
1. 加载 `config.py` 中的配置
2. 注册蓝图或路由（后续可扩展）
3. 三个端点：
   - `GET /` → 返回 `templates/index.html`
   - `GET /api/ping` → 返回 JSON `{"status": "ok"}`
   - `GET /api/project` → 暂时返回空项目JSON `{"schema_version": "1.0", "project": {}, "nodes": [], "manual_additions": []}`
4. `if __name__ == "__main__"` 启动debug模式
5. 注释精简，只写必要的

### config.py（配置常量）

```python
# 服务器
HOST = "0.0.0.0"
PORT = 5000
DEBUG = True

# 数据库路径
DATA_DIR = "data"
PROJECT_JSON = "data/project.json"
PARTS_DB = "memory/parts.db"
CACHE_DB = "memory/cache.db"

# 应用
SECRET_KEY = "dev-key-change-in-production"
```

### core/schema.py（JSON Schema定义）

从 `docs/SCHEMA.md` 中提取顶层结构的核心定义，用 Python 类型/类封装：

- `Project` 数据类（name, equipment_name, description 等）
- `Node` 数据类（node_id, name, executor, detection, flow, outcomes, notes）
- `Executor` 数据类
- `Detection` 数据类
- `Flow` 数据类
- `Outcome` 数据类
- 每个数据类包含默认值，方便构造空对象
- 一个 `empty_project()` 函数返回初始空JSON结构

不要写pydantic验证器，V1用纯标准库。

### templates/index.html

完整的HTML5结构（`<!DOCTYPE html>` + `<head>` + `<body>`），但内容为空白。为后续留扩展空间即可。

### static/js/editor.js

空文件，包含：
```javascript
// SFC Editor - Placeholder
// Task phase3-001 created at 2026-10-05
console.log("Editor ready.");
```

### static/js/svg-render.js

同上，SVG渲染器占位。

### requirements.txt

```
flask>=3.0,<4.0
```

仅声明这一个依赖，不用别的。

## 约束条件

1. **只写骨架，不实现任何业务逻辑** — 编辑器交互、节点拖拽、连线都不涉及
2. **Python版本兼容** — Windows环境，Python 3.10+
3. **禁止引入未声明的依赖** — requirements.txt里没写的包不准import
4. **schema.py用标准库数据类** — 不用pydantic
5. **index.html是合法HTML5** — 能过W3C基本校验
6. **遵守已有.gitignore规则** — 不改原有的，只在末尾追加本项目新增的条目

## 自检清单（WorkBuddy完成后自己跑）

必须逐项通过，不能跳过：

- [ ] `pip install -r requirements.txt` — 安装成功无报错
- [ ] `python app.py` — 能启动且不报错（终端无异常堆栈）
- [ ] `curl http://localhost:5000/api/ping` — 返回 `{"status": "ok"}`
- [ ] `curl http://localhost:5000/` — 返回HTML文档（哪怕内容是空的）
- [ ] `curl http://localhost:5000/api/project` — 返回符合Schema的空JSON
- [ ] `Ctrl+C` — 关闭正常，无残留进程
- [ ] 所有文件编码为UTF-8

如果任何一项失败，修复后再重新检查。不要报告"通过了"。

## 完成标准

当所有自检项通过后，在以下位置写入结果报告：

```
tasks/done/task-phase3-001-done.json
```

格式如下：

```json
{
  "task_id": "phase3-001",
  "title": "Flask骨架与项目结构",
  "status": "DONE",
  "completed_at": "ISO8601时间戳",
  "files_created": ["app.py", "config.py", ...],
  "files_modified": [".gitignore"],
  "self_check_results": {
    "pip_install": "PASS",
    "server_start": "PASS",
    "ping_endpoint": "PASS",
    "home_page": "PASS",
    "project_endpoint": "PASS",
    "server_shutdown": "PASS",
    "encoding_utf8": "PASS"
  },
  "notes": "如果没有注意事项就写null",
  "git_hash_if_available": "提交哈希或null"
}
```

然后执行：
```bash
cd D:\Projects\electrical-flow-tool && git add -A && git commit -m "phase3-001: Flask骨架与项目结构"
```

完成后Claude（Manager）会来验收。

