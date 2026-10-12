# Task: phase3-006 — BOM 预览与导出

## 基本信息

| 字段 | 内容 |
|------|------|
| **task_id** | `phase3-006` |
| **title** | BOM预览与导出 |
| **status** | `ASSIGNED` |
| **assigned_to** | WorkBuddy |
| **created_by** | Claude (Manager) |
| **depends_on** | `phase3-005` |
| **created_at** | 2026-10-06 |

## 目标

在画布上实现 BOM（物料清单）功能：
1. 点击按钮打开 BOM 面板，列出项目中所有节点的元器件信息
2. BOM 表格包含列：序号、名称、类型、型号、规格、数量
3. 支持按执行器类型分组统计
4. 支持导出为 CSV 文件（通过浏览器下载）

## 需要读取的文件

| 文件 | 用途 |
|------|------|
| `D:\Projects\electrical-flow-tool\tasks\done\task-phase3-005-done.json` | 确认上一步交付物的代码结构 |
| `D:\Projects\electrical-flow-tool\templates\index.html` | 现有页面结构 |
| `D:\Projects\electrical-flow-tool\static\js\editor.js` | 核心编辑器逻辑 |
| `D:\Projects\electrical-flow-tool\core\schema.py` | Executor/Outcome/Flow 数据类定义 |
| `D:\Projects\electrical-flow-tool\static\css\style.css` | 现有样式 |

## 产出物

以下文件会被修改：

```
templates/index.html                 ← 修改：添加 BOM 模态框/区域
static/js/editor.js                  ← 修改：BOM 生成逻辑 + 导出
static/css/style.css                 ← 修改：BOM 表格样式
```

**绝对不改动**：任何 Python 后端文件（app.py, core/*, config.py）、data目录、文档文件。

### 关键设计

BOM 数据来源于已保存的节点列表。前端需要：
1. 从 `/api/nodes` 获取所有节点
2. 遍历每个节点的 `executor` 字段（type, model, parameters）
3. 按执行器类型聚合统计数量
4. 渲染为表格

```javascript
// 示例：从节点列表生成 BOM 行
function generateBomRow(node) {
  const exec = node.executor || {};
  return {
    name: node.name,
    type: exec.type || "",
    model: exec.model || "",
    specs: Object.entries(exec.parameters || {}).map(([k,v]) => `${k}:${v}`).join(", "),
    count: 1
  };
}
```

## 约束条件

1. **纯前端实现** — 不修改任何后端代码
2. **复用已有代码架构** — 不重写拖拽/连线/属性面板
3. **BOM 数据实时从后端同步** — 每次打开 BOM 面板时重新请求 /api/nodes
4. **导出使用浏览器原生 download** — 创建 Blob → URL.createObjectURL → a.download
5. **CSV 编码为 UTF-8 with BOM** — Excel 打开中文才不会乱码
6. **保留现有功能不变** — 不能影响拖拽、连线、删除等交互

## 自检清单

必须逐项通过，不能跳过：

- [ ] 浏览器打开页面，能看到 BOM 触发入口（顶部 Header 或侧边栏按钮）
- [ ] 点击入口后弹出 BOM 表格，列出所有已保存节点的元器件
- [ ] 表格包含正确列（名称、类型、型号、规格、数量）
- [ ] 添加 3 个不同执行器类型的节点后，BOM 能正确显示各自的 executor.info
- [ ] 按 "导出CSV" 按钮成功下载 .csv 文件
- [ ] 用 Excel 打开下载的 CSV，中文正常显示（UTF-8 with BOM）
- [ ] 删除某个节点后再开 BOM，该节点不再出现在列表中
- [ ] 关闭 BOM 面板再打开，数据已刷新（重新请求了 /api/nodes）
- [ ] 不影响其他功能的正常使用（拖拽、连线、保存都不受影响）
- [ ] `python app.py` 启动正常，无报错

如果任何一项失败，修复后再重新检查。不要报告"通过了"。

## 完成标准

全部自检项通过后，写入结果报告：

```
tasks/done/task-phase3-006-done.json
```

然后通知 Claude（Manager）验收。
