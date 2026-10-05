# Task Daemon — 多Agent自动交互引擎

> 版本: v0.1 | 创建日期: 2026-10-05
> 用途: 管理Claude（Manager）和WorkBuddy（Executor）之间的任务流转，无需人工介入

## 架构

```
┌───────────────┐                  ┌───────────────┐
│  Task Daemon   │◄═══════════►│  Task Daemon   │
│  (Claude侧)    │              │  (WorkBuddy侧)  │
│               │   TASK_QUEUE   │               │
│  调度器        │   (共享JSON)   │  执行器        │
│  验收器        │              │  编码器        │
└───────────────┘              └───────────────┘
         │                              │
         ▼                              ▼
    Claude Code实例              Tencent WorkBuddy
```

两个Daemon通过共享文件系统进行通信，不依赖网络。每个Agent运行一个daemon进程，持续监听任务队列的状态变化。

## 核心数据文件

### 1. task_queue.json — 任务队列（唯一数据源）

```json
{
  "version": 1,
  "tasks": [
    {
      "task_id": "phase3-001",
      "title": "Flask骨架与项目结构",
      "status": "ASSIGNED",
      "assigned_to": "executor",     // "manager" | "executor"
      "created_at": "2026-10-05T10:00:00",
      "updated_at": "2026-10-05T10:00:00",
      "priority": 1,
      "depends_on": null,            // 前置Task的ID列表
      "source_file": "tasks/active/task-phase3-001-flask-skeleton.md",
      "result_file": "tasks/done/task-phase3-001-done.json",
      "review_log": "tasks/review_log/task-phase3-001-review.md",
      "fix_file": "tasks/active/task-phase3-001-fix.md",
      "self_check_results": {},
      "notes": "",
      "max_retries": 3,
      "retry_count": 0,
      "error_message": ""
    }
  ]
}
```

### 2. agents.json — Agent配置

```json
{
  "manager": {
    "name": "Claude-Manager",
    "listen_port": 8765,
    "callback_url": "http://localhost:8765/status"
  },
  "executor": {
    "name": "WorkBuddy-Executor",
    "listen_port": 8766,
    "callback_url": "http://localhost:8766/status"
  }
}
```

## 状态机

```
NEW → ASSIGNED → WORKING → DONE_SUBMITTED → UNDER_REVIEW
                                                    ├─ PASS → COMPLETE
                                                    └─ FAIL → NEEDS_FIX
                                                                │
                                                        (retry_count < max_retries)
                                                                │
                                                          FIX_ASSIGNED
                                                               │
                                                          WORKING → ...
```

## 调用方式

### Python SDK

```python
from task_daemon import Daemon

# Manager端启动
manager = Daemon(role="manager", host="0.0.0.0", port=8765)
manager.start()

# 添加新Task
manager.add_task({
    "task_id": "phase3-002",
    "title": "节点CRUD后端API",
    "source_file": "tasks/active/task-phase3-002-crud-api.md",
    "depends_on": ["phase3-001"]
})

# 注册验收钩子
@manager.on("phase3-001:DONE_SUBMITTED")
def review(task_data):
    # 读取实际代码做验收
    result = verify_code(task_data["task_id"])
    if result.passed:
        manager.update_status("phase3-001", "COMPLETE")
    else:
        manager.update_status("phase3-001", "NEEDS_FIX")
        manager.write_fix_instruction("phase3-001", result.errors)

# WorkBuddy端启动
executor = Daemon(role="executor", host="0.0.0.0", port=8766)
executor.start()

# 注册执行钩子
@executor.on("ASSIGNED")
def execute(task_data):
    # 读Task文件，编码实现
    output_files = execute_task(task_data["source_file"])
    executor.submit_result(task_data["task_id"], {
        "output_files": output_files,
        "self_check_results": {"build": "PASS", "server_start": "PASS"}
    })
```

### 命令行

```bash
# 启动Manager Daemon
python task_daemon.py --role manager --port 8765 --verbose

# 启动Executor Daemon
python task_daemon.py --role executor --port 8766 --verbose

# 查看队列状态
python task_daemon.py list

# 手动添加Task
python task_daemon.py add \
  --source-file tasks/active/task-phase3-002.md \
  --depends-on phase3-001

# 查询某个Task的状态
python task_daemon.py status phase3-001
```

## 文件读写协议

Daemon每500ms轮询一次 `task_queue.json`，检测状态变更。

### Writer规则

| Agent | 可操作的状态 | 写什么文件 |
|-------|-------------|-----------|
| Manager | NEW → ASSIGNED | 追加task到queue |
| Executor | ASSIGNED → WORKING → DONE_SUBMITTED | 更新task状态 + 写结果文件 |
| Manager | UNDER_REVIEW → COMPLETE / NEEDS_FIX | 写review_log + fix指令 |

### 防冲突机制

- 使用文件锁（fcntl或Windows LockFileEx）防止并发写入
- 每次write先写临时文件（`.tmp`），原子rename覆盖原文件
- version字段防止脏读

## 集成步骤

### Claude（Manager）集成

1. 将 `task_daemon.py` 放在项目根目录
2. 以 `--role manager` 启动daemon
3. 在Claude的系统prompt中加入daemon命令：
   - 当看到 `tasks/active/` 有新Task时 → 调 daemon add
   - 当收到 `tasks/done/` 有报告时 → 调 daemon review
   - 验收后调 daemon update

### WorkBuddy（Executor）集成

1. 给WorkBuddy看这个文件和 `WORKBUDDY.md`
2. 告知WorkBuddy的任务路径是 `D:\Projects\electrical-flow-tool\tasks\`
3. WorkBuddy的hook：
   - 定期读 `task_queue.json` 检查有没有ASSIGNED给自己
   - 有 → 读source_file → 编码 → submit_result

### 用户只需要的操作

- **开一个Terminal跑daemon**: `python D:\Projects\electrical-flow-tool\task_daemon.py --role manager`
- **让WorkBuddy开始干活**: 告诉它去D:\Projects\electrical-flow-tool看新任务
- 剩下的全自动循环: 分配→执行→提交→验收→下一轮
