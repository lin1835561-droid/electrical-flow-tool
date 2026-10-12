# Task: phase3-002 — 节点CRUD后端API

## 基本信息

| 字段 | 内容 |
|------|------|
| **task_id** | `phase3-002` |
| **title** | 节点CRUD后端API |
| **status** | `ASSIGNED` |
| **assigned_to** | WorkBuddy |
| **created_by** | Claude (Manager) |
| **depends_on** | `phase3-001` |
| **created_at** | 2026-10-06 |

## 目标

在 Flask 骨架基础上，增加节点（Node）的完整 CRUD API：
- `POST /api/nodes` — 创建节点
- `GET /api/nodes/<node_id>` — 获取单个节点
- `PUT /api/nodes/<node_id>` — 更新节点
- `DELETE /api/nodes/<node_id>` — 删除节点
- `GET /api/nodes` — 列出所有节点

节点数据持久化到本地 JSON 文件 `data/nodes.json`。

## 需要读取的文件

| 文件 | 用途 |
|------|------|
| `D:\Projects\electrical-flow-tool\core\schema.py` | Node 数据类定义（必须严格匹配字段和默认值） |
| `D:\Projects\electrical-flow-tool\core\__init__.py` | 包的导入路径 |
| `D:\Projects\electrical-flow-tool\app.py` | 现有入口（需要在此注册节点路由） |
| `D:\Projects\electrical-flow-tool\config.py` | 配置常量 |
| `D:\Projects\electrical-flow-tool\tasks\done\task-phase3-001-done.json` | 确认上一步交付边界 |

## 产出物

以下文件会被修改或新增（相对于 Phase3-001 的基准）：

```
core/node_api.py          ← 新增：节点 CRUD 逻辑 + Flask Blueprint
data/                     ← 新增目录
└── nodes.json            ← 新增：节点数据存储（JSON数组）
app.py                    ← 修改：注册 node_bp 蓝图
.gitignore                ← 可能追加 data/ 目录忽略规则（可选）
```

**绝对不改动**：`config.py`、`schema.py`（结构不变）、前端文件（templates/static）、Charter/Docs。

## 具体实现要求

### core/node_api.py

新建文件，包含：

1. **一个 Flask Blueprint**（`node_bp`），URL prefix 为 `/api/nodes`
2. **数据持久化函数**（纯函数，无 Flask 依赖）：
   - `_load_nodes() -> list[dict]` — 从 `data/nodes.json` 读取；文件不存在或为空时返回 `[]`
   - `_save_nodes(nodes: list[dict])` — 写入 `data/nodes.json`（确保 `data/` 目录存在，UTF-8 + indent=2）
3. **五个端点 handler**：
   - `POST /` — 接收 JSON body，校验必需字段（`name`, `type`），自动生成 `node_id`（当前最大ID+1），返回创建的节点（含生成的 ID）。400 如果缺少必需字段。
   - `GET /` — 返回所有节点的列表（数组）。空项目返回 `[]`。
   - `GET /<int:node_id>` — 返回指定 ID 的节点。不存在则 404。
   - `PUT /<int:node_id>` — 用请求体中的字段替换节点现有值。`node_id` 本身不可改。不存在则 404。允许部分字段更新（只更新提供的字段）。
   - `DELETE /<int:node_id>` — 删除节点。不存在则 404。成功返回 `{"deleted": true}`。
4. **每个 handler 都有精简 docstring**。
5. **不引入 pydantic/SQLAlchemy**，纯标准库 + Flask。

### app.py 改动

只加一行：在 app 初始化后注册蓝图。

```python
from core.node_api import node_bp
app.register_blueprint(node_bp)
```

其余代码一个字都不动。

### data/nodes.json

初次创建时自动写一个空的 `[]`（由首次 POST 时触发，不需要预建文件）。

## 约束条件

1. **节点 ID 从 1 开始自增**，不允许用户传入 nodeId 字段来覆盖
2. **必需字段**：`name`（非空字符串）、`type`（必须是 `step|merge|branch|end` 之一，引用 schema.py 的 NODE_TYPES）
3. **可选字段**：`executor`, `detection`, `flow`, `outcomes`, `notes`（如不提供则用 schema.py 中数据类的默认值）
4. **HTTP 状态码严格**：200 成功、201 创建、400 参数错误、404 不存在
5. **响应格式统一**：成功返回 `{..., "id": N}` 或 `{success: true}`；错误返回 `{error: "原因"}`
6. **并发安全 V1 不求**：单进程单实例假设下不考虑竞态
7. **严格遵守 `schema.py` 的数据结构**——不要自行增减字段名

## 自检清单

必须逐项通过，不能跳过：

- [ ] `pip install flask` — 环境已有 flask，直接通过
- [ ] `python app.py` — 启动无报错
- [ ] `curl -X POST http://localhost:5000/api/nodes -H "Content-Type: application/json" -d '{"name":"推料","type":"step"}'` — 返回 201，含 `"id": 1`
- [ ] `curl http://localhost:5000/api/nodes/1` — 返回刚才创建的节点
- [ ] `curl -X PUT http://localhost:5000/api/nodes/1 -H "Content-Type: application/json" -d '{"name":"推料2"}'` — 返回 200，name 改为推料2，其他字段保留默认值
- [ ] `curl -X POST http://localhost:5000/api/nodes -H "Content-Type: application/json" -d '{"type":"step"}'` — 返回 400（缺 name）
- [ ] `curl -X POST http://localhost:5000/api/nodes -H "Content-Type: application/json" -d '{"name":"test","type":"invalid"}'` — 返回 400（type 非法）
- [ ] `curl http://localhost:5000/api/nodes/999` — 返回 404
- [ ] `curl -X DELETE http://localhost:5000/api/nodes/1` — 返回 200，`{"deleted": true}`
- [ ] `curl http://localhost:5000/api/nodes` — 删除后应为空数组 `[]`
- [ ] 所有新增文件 UTF-8 编码

如果任何一项失败，修复后重跑。不要报告"通过了"。

## 完成标准

全部自检项通过后，按如下格式写入结果报告：

```
tasks/done/task-phase3-002-done.json
```

然后通知 Claude（Manager）验收。
