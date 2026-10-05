#!/usr/bin/env python3
"""Orchestrator — 多Agent协作编排器(纯管理端)

不自动拉起Agent。只管理task_queue.json的状态流转和数据校验。
Agent通过命令行手动调用，或由用户指示何时推进状态。

用法:
  python orchestrator.py list             # 列出所有Task
  python orchestrator.py add <id> <title> <source-file> [--depends-on ID...]
  python orchestrator.py status <task_id>
  python orchestrator.py pull --role manager   # Manager拉取待处理任务
  python orchestrator.py pull --role executor  # Executor拉取待执行任务
  python orchestrator.py submit <task_id>      # Executor提交完成
  python orchestrator.py approve <task_id>     # Manager验收通过
  python orchestrator.py reject <task_id> -r '原因'  # Manager验收失败
"""

import json
import time
import os
from datetime import datetime, timezone
from pathlib import Path
from enum import Enum


# ─── 常量 ────────────────────────────────────────────────────

PROJECT_DIR = Path(__file__).parent.resolve()
QUEUE_FILE = PROJECT_DIR / "task_queue.json"
VERSION_FILE = PROJECT_DIR / ".orchestrator.version"
POLL_INTERVAL = 0.5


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


def _find_task(q: dict, tid: str):
    """查找task字典"""
    for t in q["tasks"]:
        if t["task_id"] == tid:
            return t
    return None


# ─── CLI命令 ─────────────────────────────────────────────────

def main():
    import argparse

    parser = argparse.ArgumentParser(description="Orchestrator — Multi-Agent Coordination")
    sub = parser.add_subparsers(dest="command")

    # start (轮询模式)
    sp_start = sub.add_parser("start", help="Start monitoring loop")
    sp_start.add_argument("--role", required=True, choices=["manager", "executor"])

    # list
    sub.add_parser("list", help="List all tasks")

    # status
    sp_status = sub.add_parser("status", help="Show task status")
    sp_status.add_argument("task_id", nargs="?")

    # add
    sp_add = sub.add_parser("add", help="Add a new task")
    sp_add.add_argument("task_id")
    sp_add.add_argument("title")
    sp_add.add_argument("source_file")
    sp_add.add_argument("--depends-on", nargs="*", default=[], metavar="ID")

    # pull (拉取待办)
    sp_pull = sub.add_parser("pull", help="Pull next pending task")
    sp_pull.add_argument("--role", required=True, choices=["manager", "executor"])

    # submit
    sp_submit = sub.add_parser("submit", help="Executor submits completion")
    sp_submit.add_argument("task_id")

    # approve
    sp_approve = sub.add_parser("approve", help="Manager approves (pass)")
    sp_approve.add_argument("task_id")

    # reject
    sp_reject = sub.add_parser("reject", help="Manager rejects (needs fix)")
    sp_reject.add_argument("task_id")
    sp_reject.add_argument("-r", "--reason", type=str, default="未说明失败原因")

    args = parser.parse_args()

    # init queue
    if not QUEUE_FILE.exists() or QUEUE_FILE.stat().st_size == 0:
        _write_queue({"version": 1, "agent_roles": {}, "tasks": []})

    # ── Commands ──

    if args.command == "start":
        _start_loop(args.role)

    elif args.command == "list":
        q = _read_queue()
        tasks = q.get("tasks", [])
        icons = {
            "COMPLETE": "[OK]", "UNDER_REVIEW": "[REVIEWING]", "DONE_SUBMITTED": "[SUBMITTED]",
            "NEEDS_FIX": "[FIX]", "WORKING": "[WORKING]", "ASSIGNED": "[ASSIGNED]", "NEW": "[NEW]"
        }
        if not tasks:
            print("队列是空的。使用 `python orchestrator.py add ...` 添加任务。")
            return
        for t in tasks:
            icon = icons.get(t["status"], "?")
            print(f"[{t['task_id']}] {t['title']} ({t['status']})")

    elif args.command == "status":
        tid = getattr(args, 'task_id', None)
        q = _read_queue()
        if tid:
            t = _find_task(q, tid)
            if t:
                print(json.dumps(t, indent=2, ensure_ascii=False))
            else:
                print(f"Task {tid} 不存在")
        else:
            print("用法: python orchestrator.py status <task_id>")

    elif args.command == "add":
        q = _read_queue()

        # 检查前置任务是否都完成了
        deps = args.depends_on or []
        all_deps_met = True
        for dep_id in deps:
            dep_task = _find_task(q, dep_id)
            if not dep_task:
                print(f"[ERROR] 依赖任务 {dep_id} 不存在")
                return
            if dep_task.get("status") != TaskStatus.COMPLETE.value:
                all_deps_met = False
                print(f"[WARN] 依赖任务 {dep_id} 尚未完成 (当前: {dep_task.get('status')})")

        # 根据前置条件决定初始状态
        initial_status = TaskStatus.ASSIGNED.value if all_deps_met else TaskStatus.NEW.value

        task = {
            "task_id": args.task_id,
            "title": args.title,
            "status": initial_status,
            "assigned_to": Role.EXECUTOR.value,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "priority": 1,
            "depends_on": deps,
            "source_file": args.source_file,
            "result_file": f"tasks/done/task-{args.task_id}-done.json",
            "review_log": f"tasks/review_log/{args.task_id}-review.md",
            "fix_file": f"tasks/active/{args.task_id}-fix.md",
            "self_check_results": {},
            "notes": "",
            "max_retries": 3,
            "retry_count": 0,
            "error_message": ""
        }
        q["tasks"].append(task)
        _write_queue(q)
        if all_deps_met:
            print(f"[ADD] Task {args.task_id} 已添加到队列 (状态: ASSIGNED, 可直接执行)")
        else:
            print(f"[ADD] Task {args.task_id} 已添加到队列 (状态: NEW, 等待前置任务完成)")
        print(f"       前置: {deps or '无'}")

    elif args.command == "pull":
        role = Role(args.role)
        q = _read_queue()

        if role == Role.EXECUTOR:
            # Executor拉取下一个待执行的Task
            target = [TaskStatus.ASSIGNED.value, TaskStatus.NEEDS_FIX.value]
            for t in q["tasks"]:
                if (t.get("assigned_to") == Role.EXECUTOR.value and
                    t.get("status") in target):
                    source = t.get("source_file", "")
                    status_desc = "新分配" if t["status"] == TaskStatus.ASSIGNED.value else "需修正"

                    print(f"[PULL {args.role.upper()}] {t['title']} ({status_desc})")
                    print(f"  Task ID: {t['task_id']}")
                    print(f"  源文件:  {source}")
                    print(f"  重试次数: {t.get('retry_count', 0)}/{t.get('max_retries', 3)}")

                    if source:
                        fpath = PROJECT_DIR / source
                        if fpath.exists():
                            content = fpath.read_text(encoding="utf-8")
                            print(f"\n{'=' * 60}")
                            print(content)
                            print(f"{'=' * 60}")

                            # 自动标记为 WORKING
                            t["status"] = TaskStatus.WORKING.value
                            t["updated_at"] = datetime.now(timezone.utc).isoformat()
                            _write_queue(q)
                            print(f"\n  → 状态已变更为 WORKING")
                            print(f"  → 完成后运行: python orchestrator.py submit {t['task_id']}")
                        else:
                            print(f"  [WARN] 找不到源文件: {source}")
                    else:
                        print(f"  [WARN] 没有源文件")
                    return

            print(f"[PULL {args.role.upper()}] 没有待处理的Task")
            print(f"  提示: 用 `python orchestrator.py add ...` 添加任务")

        elif role == Role.MANAGER:
            # Manager拉取待验收的Task
            for t in q["tasks"]:
                if t.get("status") == TaskStatus.DONE_SUBMITTED.value:
                    result_file = t.get("result_file", "")

                    print(f"[PULL {args.role.upper()}] Task {t['task_id']} 等待验收: {t['title']}")
                    print(f"  自检结果: {t.get('self_check_results', {})}")

                    if result_file:
                        fpath = PROJECT_DIR / result_file
                        if fpath.exists():
                            content = fpath.read_text(encoding="utf-8")
                            print(f"\n{'=' * 60}")
                            print(f"提交报告:")
                            print(content)
                            print(f"{'=' * 60}")

                            # 标记为 UNDER_REVIEW
                            t["status"] = TaskStatus.UNDER_REVIEW.value
                            t["updated_at"] = datetime.now(timezone.utc).isoformat()
                            _write_queue(q)
                            print(f"\n  → 状态已变更为 UNDER_REVIEW")
                            print(f"  → 验收后运行:")
                            print(f"       python orchestrator.py approve {t['task_id']}")
                            print(f"       python orchestrator.py reject {t['task_id']} -r '原因'")
                        else:
                            print(f"  [WARN] 找不到报告文件: {result_file}")
                    return

            print(f"[PULL {args.role.upper()}] 没有待验收的Task")

    elif args.command == "submit":
        q = _read_queue()
        task = _find_task(q, args.task_id)
        if not task:
            print(f"Task {args.task_id} 不存在")
            return

        old = task.get("status", "")
        if old not in (TaskStatus.WORKING.value, TaskStatus.NEEDS_FIX.value):
            print(f"Task {args.task_id} 当前状态是 {old}，不能提交结果")
            return

        task["status"] = TaskStatus.DONE_SUBMITTED.value
        task["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_queue(q)
        print(f"[SUBMIT] Task {args.task_id} 变更为 DONE_SUBMITTED")
        print(f"  下一步: python orchestrator.py approve {args.task_id} (通过)")
        print(f"         python orchestrator.py reject {args.task_id} -r '原因' (不通过)")

    elif args.command == "approve":
        q = _read_queue()
        task = _find_task(q, args.task_id)
        if not task:
            print(f"Task {args.task_id} 不存在")
            return

        if task.get("status") != TaskStatus.UNDER_REVIEW.value:
            print(f"Task {args.task_id} 当前状态 {task.get('status')}，需先等Executor提交并Managerser review")
            return

        task["status"] = TaskStatus.COMPLETE.value
        task["updated_at"] = datetime.now(timezone.utc).isoformat()
        task["notes"] = "验收通过"
        _write_queue(q)
        print(f"[APPROVE] PASS: Task {args.task_id} 验收通过")

    elif args.command == "reject":
        q = _read_queue()
        task = _find_task(q, args.task_id)
        if not task:
            print(f"Task {args.task_id} 不存在")
            return

        if task.get("status") != TaskStatus.UNDER_REVIEW.value:
            print(f"Task {args.task_id} 当前状态 {task.get('status')}，需先等Executor提交并被review")
            return

        retry = task.get("retry_count", 0) + 1
        max_retry = task.get("max_retries", 3)
        task["status"] = TaskStatus.NEEDS_FIX.value
        task["retry_count"] = retry
        task["error_message"] = args.reason
        task["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_queue(q)

        if retry >= max_retry:
            print(f"[REJECT] FAIL: Task {args.task_id} 达到最大重试次数({max_retry}), 需要人工干预")
        else:
            print(f"[REJECT] FAIL: Task {args.task_id} 验收不通过")
            print(f"  原因: {args.reason}")
            print(f"  重试: {retry}/{max_retry}")
            print(f"  下一步: 告诉WorkBuddy修复后重新submit")

    else:
        parser.print_help()


# ─── 监听循环 ────────────────────────────────────────────────

def _start_loop(role_name: str):
    """轮询模式：持续检测状态变化并通知"""
    print(f"[{role_name.upper()}] Orchestrator 启动 (轮询模式)")
    print(f"{'═' * 60}")

    last_ver = _get_version()
    seen = {}

    while True:
        try:
            q = _read_queue()
            current_ver = _get_version()

            if current_ver > last_ver:
                for t in q["tasks"]:
                    tid = t["task_id"]
                    old = seen.get(tid, "")
                    cur = t.get("status", "?")

                    if old != cur:
                        arrow = {
                            "NEW": "新建", "ASSIGNED": "分配给Executor",
                            "WORKING": "进行中", "DONE_SUBMITTED": "已完成待验收",
                            "UNDER_REVIEW": "正在验收中",
                            "COMPLETE": "✅ 验收通过", "NEEDS_FIX": "❌ 需要修正"
                        }
                        label = arrow.get(cur, cur)

                        # 角色相关提示
                        hint = ""
                        if role_name == "manager" and cur == TaskStatus.DONE_SUBMITTED.value:
                            hint = "\n  → 提示: python orchestrator.py approve/reject " + tid
                        elif role_name == "executor" and cur in (TaskStatus.ASSIGNED.value, TaskStatus.NEEDS_FIX.value):
                            hint = "\n  → 提示: python orchestrator.py pull --role executor"

                        print(f"\n[{tid}] {old} → {cur} ({label})")
                        if hint:
                            print(hint)

                        seen[tid] = cur

                last_ver = current_ver

            time.sleep(POLL_INTERVAL)

        except KeyboardInterrupt:
            print("\n[STOP] 收到中断信号")
            break


if __name__ == "__main__":
    main()
