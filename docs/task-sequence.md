# Phase 3 任务序列 — SFC流程图编辑器

> 创建日期: 2026-10-05
> 说明: 将SFC编辑器拆成串行Task序列，每个Task有明确输入输出和验收标准

---

## Task 1: Flask骨架与项目结构

**目标**: 建立可运行的Flask基础框架

**改动范围**:
```
D:\Projects\electrical-flow-tool\
├── app.py                  # ← 新建，Flask入口（ping接口+模板路由）
├── config.py               # ← 新建，配置常量（端口、数据库路径）
├── templates/
│   └── index.html          # ← 新建，主页面占位（空白HTML）
├── static/
│   ├── css/style.css       # ← 新建，空样式文件
│   ├── js/
│   │   ├── editor.js       # ← 新建，前端逻辑（暂时为空函数）
│   │   └── svg-render.js   # ← 新建，SVG渲染器（暂时为空函数）
├── core/
│   └── schema.py           # ← 新建，JSON Schema定义（读SCHEMA.md写入）
├── requirements.txt        # ← 新建，依赖列表
└── .gitignore              # ← 更新
```

**验收标准**:
1. `pip install -r requirements.txt` 成功
2. `python app.py` 启动后访问 `http://localhost:5000/` 返回空HTML页面
3. GET `/api/ping` 返回 `{"status": "ok"}`
4. 编译无报错

**约束**:
- 只写骨架，不实现任何业务逻辑
- index.html是完整HTML但内容为空白（给后续留空间）
- Python代码只导入声明中出现的库，不要引入新依赖

**自检清单**:
- [ ] pip install requirements.txt 成功
- [ ] python app.py 能启动且不报错
- [ ] curl http://localhost:5000/api/ping 返回 {"status": "ok"}
- [ ] curl http://localhost:5000/ 返回HTML（哪怕是空的）
- [ ] Ctrl+C关闭正常

---

## Task 2: 节点CRUD后端API

**前置条件**: Task 1 验收通过

**目标**: 实现节点的增删改查API，JSON实时持久化

**改动范围**:
```
D:\Projects\electrical-flow-tool\
├── app.py                  # 修改，添加以下API端点
│   ├── GET  /api/project     → 读取当前JSON
│   ├── POST /api/project     → 保存/覆盖整个JSON
│   ├── POST /api/nodes       → 新增一个节点
│   ├── PUT  /api/nodes/<id>  → 修改节点属性
│   └── DEL  /api/nodes/<id>  → 删除节点
├── core/
│   └── schema.py           # 修改，加入json_data模块（读写JSON文件）
└── data/                   # 运行时目录
    └── project.json         # ← 运行时自动生成
```

**验收标准**:
1. POST `/api/nodes` 传 `{"name":"A","type":"cylinder",...}` → 返回带node_id=1的新节点
2. GET `/api/project` → 返回包含所有节点的完整JSON
3. PUT `/api/nodes/1` 修改属性 → 验证被持久化
4. DEL `/api/nodes/1` → 该节点消失，其余节点不受影响
5. JSON文件格式符合 `docs/SCHEMA.md` 的顶层结构要求

**约束**:
- JSON文件是唯一数据源，不用SQLite（编辑器阶段不需要DB）
- node_id按递增分配，删除后不复用已分配的ID
- 每个API都要做基本校验（缺必填字段返回400错误）

**自检清单**:
- [ ] POST /api/nodes 添加3个不同属性的节点
- [ ] GET /api/project 返回完整JSON
- [ ] PUT修改其中1个节点
- [ ] DEL删除其中1个节点
- [ ] 再次GET验证删除生效且其余完好
- [ ] 直接编辑project.json也能被正确读取（手动插入场景模拟）

---

## Task 3: 前端SVG画布与节点拖拽

**前置条件**: Task 2 验收通过

**目标**: 在浏览器中显示SVG画布，用户能从工具栏拖拽方块到画布上

**改动范围**:
```
D:\Projects\electrical-flow-tool\
├── templates/
│   └── index.html          # 修改，添加SVG画布区域 + 左侧工具栏
├── static/
│   ├── css/style.css       # 修改，布局样式
│   └── js/editor.js        # 修改，拖拽逻辑
```

**验收标准**:
1. 打开页面看到左侧工具栏（列有: 气缸/伺服/传送带/传感器/指示灯/急停）
2. 点击工具栏上的类型 → 在画布上出现一个对应方块的SVG元素
3. 方块可在画布上自由拖动
4. 双击方块弹出输入框，可编辑节点名称
5. 每次画布变化自动POST保存到后端

**约束**:
- 使用原生SVG DOM操作，不引入Fabric.js或Konva等第三方库
- 工具栏只显示图标+文字（不是下拉菜单），保持简单
- 方块最小尺寸 80×50px，颜色按类型区分（统一用蓝色系）

**自检清单**:
- [ ] 拖入5个不同形状的方块
- [ ] 每个方块都能自由拖动到新位置
- [ ] 双击改名后PUT API被调用
- [ ] 刷新页面后之前的方块还在（从GET加载）
- [ ] 浏览器控制台无报错

---

## Task 4: 连线功能

**前置条件**: Task 3 验收通过

**目标**: 支持在节点间拉线，多条入线表示AND关系

**改动范围**:
```
D:\Projects\electrical-flow-tool\
├── templates/
│   └── index.html          # 修改，添加SVG连线层
├── static/
│   └── js/editor.js        # 修改，连线交互逻辑
```

**验收标准**:
1. 鼠标悬停在方块右侧出连接点（port）→ 按住左键拖动到另一个方块的左侧port
2. 线条自动调整（跟随拖动中的方块移动）
3. 右键点击方块可以设置条件文本（如"检测成功""超时未到位"）
4. 连线的 `triggers` 属性写入节点的JSON中
5. 同一个节点可以有多个入线（AND关系，多条线 = 所有前置完成才进入）

**约束**:
- 连线用SVG `<path>` 绘制，带箭头方向
- 不支持回路检测（V1不做这个，后续加）
- 连线不能遮挡方块文字

**自检清单**:
- [ ] 画出5条连线，包括1条多入线场景
- [ ] 拖动节点后连线同步跟随
- [ ] 右键设置条件文本后提交，GET返回JSON中triggers正确
- [ ] 删除某个节点时，关联的连线也自动清除

---

## Task 5: 属性面板与失败处理分支

**前置条件**: Task 4 验收通过

**目标**: 选中节点后右侧弹出属性面板，填写执行器参数和失败处理逻辑

**改动范围**:
```
D:\Projects\electrical-flow-tool\
├── templates/
│   └── index.html          # 修改，右侧属性面板UI
├── static/
│   ├── css/style.css       # 修改，面板样式
│   └── js/editor.js        # 修改，面板数据绑定+提交
```

**验收标准**:
1. 点击画布上的节点 → 右侧弹出属性面板
2. 面板内容随节点类型动态变化：
   - cylinder类型 → 型号、控制模式(单电控/双电控下拉)（不记缸径/行程等机械尺寸）
   - servo类型 → 位移距离(mm)、速度(mm/s)
   - 其他类型 → 通用备注框
3. 检测元件区域: 类型下拉选择 + 信号别名输入框
4. 失败处理: 动作类型下拉(alarm_stop/alarm_pause/retry/ignore) + 下一步节点选择
5. 修改后自动保存，与后端JSON完全同步

**约束**:
- 面板最大宽度 350px，超过换行
- 下拉选项来源参考 `docs/SCHEMA.md` 的定义
- 属性变更后立即触发PUT API（不加延迟）

**自检清单**:
- [ ] 对不同类型节点测试属性面板（cylinder/servo/other）
- [ ] 填完全部字段后GET验证JSON结构正确
- [ ] 失败处理的on_fail_action值和target_node都写入
- [ ] 面板切换节点时无卡顿/数据错乱

---

## Task 6: BOM预览与导出

**前置条件**: Task 5 验收通过

**目标**: 底部面板实时显示BOM汇总，提供JSON导出按钮

**改动范围**:
```
D:\Projects\electrical-flow-tool\
├── templates/
│   └── index.html          # 修改，底部BOM面板 + 导出按钮
├── static/
│   └── js/editor.js        # 修改，BOM计算逻辑
└── core/
    └── schema.py           # 修改，add bom_summary()函数
```

**验收标准**:
1. 底部显示水平BOM面板（可折叠），列出各类元件的数量统计
2. 每类显示: 型号 + 数量 + 来源节点号
3. 同一型号的相同类型自动合并计数
4. 点击"导出JSON"按钮下载完整的project.json文件
5. 导出的JSON严格符合 `docs/SCHEMA.md` v1.0格式

**约束**:
- BOM在前端实时计算，不调后端（节省一次网络请求）
- 导出文件名格式: `{项目名称}_{设备名称}_流程表.json`

**自检清单**:
- [ ] 建5个含重复型号的设备，BOM显示合并正确
- [ ] 导出JSON并用Python json.loads()验证格式合法
- [ ] 导出文件的schema_version字段为1.0

---

## Phase 3 总验收

当以上6个Task全部Done后，进行Phase 3总体验收：

**验收脚本**:
1. 打开编辑器首页 → 应该看到干净的工具栏+画布
2. 拖入挡袋气缸（ cylinder, bore=32mm, stroke=20mm, 单电控）
3. 拖入推料气缸（servo, distance=100mm, speed=50mm/s）
4. 从挡袋→推料拉一条线，条件设为"DS-B-下降"
5. 为挡袋气缸设置失败处理: alarm_pause
6. 确认底部BOM显示: 气缸x1, 电磁阀x1, 磁性开关x1
7. 导出JSON，验证结构符合SCHEMA.md
8. 用Python的pydantic（基于core/schema.py）验证JSON合法
