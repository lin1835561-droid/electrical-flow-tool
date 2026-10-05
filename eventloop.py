#!/usr/bin/env python3
"""
EventLoop — 多Agent异步事件驱动引擎

基于文件系统的事件总线，Agent只需写一个handler文件，
引擎自动轮询队列、匹配事件、触发回调。

用法:
  # Agent侧: 写一个 handler.py，然后运行
  python eventloop.py --role manager
  python eventloop.py --role executor

  或者直接运行（会先初始化）:
  python eventloop.py init   # 创建配置和handlers目录
"""

import json
import time
import os
import sys
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from enum import Enum
from typing import Optional


# ─── 常量 ────────────────────────────────────────────────────

PROJECT_DIR = Path(__file__).parent.resolve()
QUEUE_FILE = PROJECT_DIR / "task_queue.json"
VERSION_FILE = PROJECT_DIR / ".eventloop.version"
HANDLERS_DIR = PROJECT_DIR / ".eventloop_handlers"
POLL_INTERVAL = 0.5
HANDLER_TIMEOUT = 300  # handler脚本超时秒数(默认5分钟)


class TaskStatus(str, Enum):
    NEW = "NEW"
    ASSIGNED = "ASSIGNED"
    WORKING = "WORKING"
    DONE_SUBMITTED = "DONE_SUBMITTED"
    UNDER_REVIEW = "UNDER_REVIEW"
    COMPLETE = "COMPLETE"
    NEEDS_FIX = "NEEDS_FIX"


class Role(str, Enum):
    MANAGER = "manager"
    EXECUTOR = "executor"


# ─── 初始化 ──────────────────────────────────────────────────

def do_init():
    """初始化eventloop环境和handler模板"""
    HANDLERS_DIR.mkdir(exist_ok=True)

    # init queue if needed
    if not QUEUE_FILE.exists() or QUEUE_FILE.stat().st_size == 0:
        _write_queue({"version": 1, "agent_roles": {}, "tasks": []})

    manager_handler = HANDLERS_DIR / "manager_handler.py"
    if not manager_handler.exists():
        manager_handler.write_text(MANAGER_HANDLER_TEMPLATE, encoding="utf-8")

    executor_handler = HANDLERS_DIR / "executor_handler.py"
    if not executor_handler.exists():
        executor_handler.write_text(EXECUTOR_HANDLER_TEMPLATE, encoding="utf-8")

    print("[INIT] EventLoop initialized")
    print(f"  Queue:    {QUEUE_FILE}")
    print(f"  Handlers: {HANDLERS_DIR}/")
    print(f"  Edit 'manager_handler.py' or 'executor_handler.py' to customize behavior")


MANAGER_HANDLER_TEMPLATE = '''"""
Manager Handler — Claude验证器的事件钩子

当事件触发时，这个handler会被执行。
你可以在这里做代码检查、编译测试、格式校验等自动化验证。

返回的dict包含status字段: "APPROVED" 或 "REJECTED"
如果是 REJECTED，reason字段说明原因。

Usage: 编辑这里的逻辑，让它成为你验收过程的自动化部分。
"""

import subprocess
import os
from pathlib import Path


def handle(event_data):
    """
    Args:
        event_data: dict with keys:
            task_id, title, status, source_file, result_file, review_log, fix_file
            self_check_results, notes

    Returns:
        dict: {"status": "APPROVED"} or {"status": "REJECTED", "reason": "..."}
    """
    tid = event_data["task_id"]
    result_file = event_data.get("result_file", "")

    # === 自定义验证逻辑 ===
    # 示例1: 读取提交报告看看写了什么
    if result_file:
        rpath = Path(result_file)
        if rpath.exists():
            content = rpath.read_text(encoding="utf-8")
            print(f"[MANAGER-HANDLER] Read submission report for {tid}:")
            print(content[:500])

        # 如果你能在项目根目录找到app.py, config.py等文件，
        # 在这里加验证逻辑:
        app_py = Path("app.py")
        if app_py.exists():
            code = app_py.read_text(encoding="utf-8")

            # 示例: 检查是否包含必要内容
            checks = [
                ("Flask imported", "flask" in code.lower()),
                ("ping endpoint", "ping" in code.lower()),
            ]
            for label, passed in checks:
                status = "PASS" if passed else "FAIL"
                print(f"  [{label}] {status}")

            if all(p for _, p in checks):
                return {"status": "APPROVED"}
            else:
                failed = [l for l, p in checks if not p]
                return {"status": "REJECTED", "reason": f"缺少: {', '.join(failed)}"}

    # 默认: 无法自动化验证，退回人工
    return {"status": "REJECTED", "reason": "Handler未实现针对该Task的自动化验证逻辑"}
'''


EXECUTOR_HANDLER_TEMPLATE = '''"""
Executor Handler — WorkBuddy的执行钩子

事件触发时执行此handler。它负责:
1. 读取source_file中的完整Task描述
2. 将其传递给Agent(写入临时文件或通过标准输入)
3. 等待Agent完成(可能需要外部信号)
4. 检测产出物是否存在
5. 将结果写回任务队列

注意: Python脚本本身不能启动另一个Agent进程。
所以这个handler通常只做:
- 检测到新任务后输出通知
- 检测产出文件后标记完成

实际编码工作由你在终端中告诉WorkBuddy完成。

Usage: 修改这里添加你对特定Task类型的特殊处理逻辑。
"""

import subprocess
import os
from pathlib import Path


def handle(event_data):
    """
    Args:
        event_data: dict with task info

    Returns:
        dict: {"done": True/False, "check_passed": True/False}
              When done=True, check_passed indicates if output looks correct
    """
    tid = event_data["task_id"]
    source_file = event_data.get("source_file", "")

    if not source_file:
        return {"done": False, "note": "No source file specified"}

    src_path = Path(source_file)
    if not src_path.exists():
        return {"done": False, "note": f"Source file not found: {source_file}"}

    # 读取Task描述
    content = src_path.read_text(encoding="utf-8")
    print(f"[EXECUTOR-HANDLER] Task {tid} ready for execution")
    print(f"  Source: {source_file}")
    print(f"  Title:  {event_data['title']}")
    print(f"  Content preview: ...{content[-200:]}")

    # 如果知道怎么自动验证某个Task类型，在这里加逻辑:
    # 例如: Flask骨架 → cd到项目目录 → pip install → python app.py → curl localhost

    return {"done": False, "note": "Manual confirmation required — no automation implemented for this task type yet"}
'''


# ─── 队列操作 ────────────────────────────────────────────────

def _read_queue() -> dict:
    if not QUEUE_FILE.exists():
        return {"version": 1, "agent_roles": {}, "tasks": [], "last_modified": ""}
    raw = QUEUE_FILE.read_text(encoding="utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"version": 1, "agent_roles": {}, "tasks": [], "last_modified": ""}


def _write_queue(data: dict) -> None:
    now = datetime.now(timezone.utc).isoformat()
    data["last_modified"] = now
    tmp = QUEUE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(str(tmp), str(QUEUE_FILE))
    ver = "0"
    if VERSION_FILE.exists():
        ver = VERSION_FILE.read_text().strip()
    VERSION_FILE.write_text(str(int(ver) + 1))


def _get_version() -> int:
    try:
        return int(VERSION_FILE.read_text().strip())
    except Exception:
        return 0


# ─── Handler系统 ─────────────────────────────────────────────

def _load_handler(role: str):
    """加载指定角色的handler模块"""
    handler_file = HANDLERS_DIR / f"{role}_handler.py"
    if not handler_file.exists():
        return None

    # 动态导入handler
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"{role}_handler", handler_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_handler(handler_module, event_data: dict) -> Optional[dict]:
    """执行handler并返回结果"""
    if not handler_module or not hasattr(handler_module, 'handle'):
        return None

    try:
        result = handler_module.handle(event_data)
        return result
    except Exception as e:
        print(f"[HANDLER ERROR] {e}")
        return None


# ─── 核心事件循环 ────────────────────────────────────────────

def run_loop(role: str):
    """主事件循环"""
    print(f"[EVENTLOOP] Starting ({role.upper()})")
    print(f"{'═' * 60}")
    print(f"  Watching: {QUEUE_FILE}")
    print(f"  Handler:  {HANDLERS_DIR}/{role}_handler.py")
    print(f"  Polling:  every {POLL_INTERVAL}s")
    print(f"{'─' * 60}")

    last_ver = _get_version()
    seen_events = {}  # "tid:old_status" → handled_at timestamp

    handler = _load_handler(role)

    while True:
        try:
            q = _read_queue()
            current_ver = _get_version()

            if current_ver > last_ver:
                for t in q["tasks"]:
                    tid = t["task_id"]
                    old_cached = seen_events.get(tid, "")
                    cur = t.get("status", "?")

                    if old_cached != cur:
                        event_key = f"{tid}:{cur}"

                        # 角色相关的状态转换过滤
                        relevant = False
                        if role == "manager":
                            # Manager关注: DONE_SUBMITTED, NEEDS_FIX, COMPLETE
                            if cur in (TaskStatus.DONE_SUBMITTED.value,
                                      TaskStatus.NEEDS_FIX.value,
                                      TaskStatus.COMPLETE.value,
                                      TaskStatus.UNDER_REVIEW.value):
                                relevant = True
                        elif role == "executor":
                            # Executor关注: ASSIGNED, NEEDS_FIX
                            if cur in (TaskStatus.ASSIGNED.value,
                                      TaskStatus.NEEDS_FIX.value):
                                relevant = True

                        if relevant:
                            print(f"\n[{role.upper()} EVENT] {tid} → {cur}")

                            # 调用handler
                            result = _run_handler(handler, {
                                "task_id": tid,
                                "title": t.get("title", ""),
                                "status": cur,
                                "source_file": t.get("source_file", ""),
                                "result_file": t.get("result_file", ""),
                                "review_log": t.get("review_log", ""),
                                "fix_file": t.get("fix_file", ""),
                                "self_check_results": t.get("self_check_results", {}),
                                "notes": t.get("notes", "")
                            })

                            if result:
                                if role == "manager" and isinstance(result, dict):
                                    if result.get("status") == "APPROVED":
                                        approve_event(q, tid)
                                        seen_events[tid] = cur
                                    elif result.get("status") == "REJECTED":
                                        reject_event(q, tid, result.get("reason", "自动化验证失败"))
                                        seen_events[tid] = cur
                                elif role == "executor":
                                    if isinstance(result, dict) and result.get("done"):
                                        submit_event(q, tid, result)
                                        seen_events[tid] = cur
                                    else:
                                        note = result.get("note", "") if result else ""
                                        print(f"  ↳ Handler: {note or 'waiting for manual action'}")
                                else:
                                    print(f"  ↳ Handler result: {result}")

                            seen_events[tid] = cur

                last_ver = current_ver

            time.sleep(POLL_INTERVAL)

        except KeyboardInterrupt:
            print("\n[EVENTLOOP] Stopped by user")
            break


def approve_event(q: dict, tid: str) -> None:
    """自动approve"""
    task = None
    for t in q["tasks"]:
        if t["task_id"] == tid:
            task = t
            break
    if task:
        task["status"] = TaskStatus.COMPLETE.value
        task["updated_at"] = datetime.now(timezone.utc).isoformat()
        task["notes"] = "Automated approval via handler"
        _write_queue(q)
        print(f"  → APPROVED (auto)")


def reject_event(q: dict, tid: str, reason: str) -> None:
    """自动reject"""
    task = None
    for t in q["tasks"]:
        if t["task_id"] == tid:
            task = t
            break
    if task:
        retry = task.get("retry_count", 0) + 1
        max_retry = task.get("max_retries", 3)
        task["status"] = TaskStatus.NEEDS_FIX.value
        task["retry_count"] = retry
        task["error_message"] = reason
        task["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_queue(q)
        print(f"  → REJECTED (auto): {reason} (retry {retry}/{max_retry})")


def submit_event(q: dict, tid: str, result: dict) -> None:
    """自动submit"""
    task = None
    for t in q["tasks"]:
        if t["task_id"] == tid:
            task = t
            break
    if task:
        task["status"] = TaskStatus.DONE_SUBMITTED.value
        task["updated_at"] = datetime.now(timezone.utc).isoformat()
        if "self_check_results" in result:
            task["self_check_results"] = result["self_check_results"]
        _write_queue(q)
        print(f"  → SUBMITTED (auto)")


# ─── CLI入口 ─────────────────────────────────────────────────

def main():
    import argparse

    parser = argparse.ArgumentParser(description="EventLoop — Multi-Agent Async Engine")
    sub = parser.add_subparsers(dest="command")

    sp_start = sub.add_parser("start", help="Start event loop")
    sp_start.add_argument("--role", required=True, choices=["manager", "executor"])

    sp_add = sub.add_parser("add", help="Add a new task")
    sp_add.add_argument("task_id")
    sp_add.add_argument("title")
    sp_add.add_argument("source_file")
    sp_add.add_argument("--depends-on", nargs="*", default=[], metavar="ID")

    sp_pull = sub.add_parser("pull", help="Pull pending task (manual mode)")
    sp_pull.add_argument("--role", required=True, choices=["manager", "executor"])

    sub.add_parser("list", help="List tasks")

    sp_status = sub.add_parser("status", help="Show status")
    sp_status.add_argument("task_id", nargs="?")

    args = parser.parse_args()

    if args.command == "init":
        do_init()
        return

    # Init queue if needed
    if not QUEUE_FILE.exists() or QUEUE_FILE.stat().st_size == 0:
        _write_queue({"version": 1, "agent_roles": {}, "tasks": []})

    # Ensure handlers dir exists
    HANDLERS_DIR.mkdir(exist_ok=True)

    if args.command == "start":
        run_loop(args.role)

    elif args.command == "list":
        q = _read_queue()
        tasks = q.get("tasks", [])
        icons = {"COMPLETE": "[OK]", "UNDER_REVIEW": "[REVIEWING]", "DONE_SUBMITTED": "[SUBMITTED]",
                 "NEEDS_FIX": "[FIX]", "WORKING": "[WORKING]", "ASSIGNED": "[ASSIGNED]", "NEW": "[NEW]"}
        if not tasks:
            print("队列是空的。")
            return
        for t in tasks:
            icon = icons.get(t["status"], "?")
            print(f"[{t['task_id']}] {t['title']} ({t['status']})")

    elif args.command == "status":
        tid = getattr(args, 'task_id', None)
        q = _read_queue()
        if tid:
            for t in q["tasks"]:
                if t["task_id"] == tid:
                    print(json.dumps(t, indent=2, ensure_ascii=False))
                    return
            print(f"Task {tid} 不存在")

    elif args.command == "add":
        q = _read_queue()
        deps = args.depends_on or []
        all_met = True
        for dep_id in deps:
            dep_task = None
            for t in q["tasks"]:
                if t["task_id"] == dep_id:
                    dep_task = t
                    break
            if not dep_task:
                print(f"[ERROR] 依赖 {dep_id} 不存在")
                return
            if dep_task.get("status") != TaskStatus.COMPLETE.value:
                all_met = False

        initial = TaskStatus.ASSIGNED.value if all_met else TaskStatus.NEW.value
        task = {
            "task_id": args.task_id, "title": args.title, "status": initial,
            "assigned_to": Role.EXECUTOR.value,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "priority": 1, "depends_on": deps,
            "source_file": args.source_file,
            "result_file": f"tasks/done/task-{args.task_id}-done.json",
            "review_log": f"tasks/review_log/{args.task_id}-review.md",
            "fix_file": f"tasks/active/{args.task_id}-fix.md",
            "self_check_results": {}, "notes": "",
            "max_retries": 3, "retry_count": 0, "error_message": ""
        }
        q["tasks"].append(task)
        _write_queue(q)
        print(f"[ADD] Task {args.task_id} added ({initial})")

    elif args.command == "pull":
        role = args.role
        q = _read_queue()

        targets = []
        if role == "executor":
            targets = [TaskStatus.ASSIGNED.value, TaskStatus.NEEDS_FIX.value]
        elif role == "manager":
            targets = [TaskStatus.DONE_SUBMITTED.value, TaskStatus.UNDER_REVIEW.value]

        for t in q["tasks"]:
            if t.get("status") in targets:
                source = t.get("source_file", "")
                status_desc = "待执行" if role == "executor" else "待验收"

                print(f"[PULL {role.upper()}] {t['title']} ({status_desc})")
                print(f"  ID: {t['task_id']} | Status: {t['status']}")

                if source:
                    fpath = PROJECT_DIR / source
                    if fpath.exists():
                        content = fpath.read_text(encoding="utf-8")
                        print(f"\n{'=' * 60}")
                        print(content)
                        print(f"{'=' * 60}")

                        if role == "executor":
                            t["status"] = TaskStatus.WORKING.value
                            t["updated_at"] = datetime.now(timezone.utc).isoformat()
                            _write_queue(q)
                            print(f"\n→ 状态已变更为 WORKING")
                            print(f"完成后: python eventloop.py pull --role executor 看下一条")
                        elif role == "manager":
                            result_file = t.get("result_file", "")
                            if result_file:
                                rf = PROJECT_DIR / result_file
                                if rf.exists():
                                    print(f"\n[提交报告]")
                                    print(rf.read_text(encoding="utf-8"))
                            print(f"\n验收:")
                            print(f"  python eventloop.py approve <task_id>")
                            print(f"  python eventloop.py reject <task_id> -r '原因'")
                    return

        print(f"[PULL {role.upper()}] 没有待处理的任务")

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
