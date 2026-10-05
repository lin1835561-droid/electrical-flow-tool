#!/usr/bin/env python3
"""Task Daemon — 多Agent自动交互引擎

一个基于共享文件的轻量任务队列，支持Manager和Executor两个角色之间
的自动任务流转。不依赖网络，纯文件读写+轮询检测变更。
"""

import json
import time
import os
import sys
import hashlib
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from enum import Enum

# ─── 基础类型 ────────────────────────────────────────────────

class TaskStatus(str, Enum):
    NEW = "NEW"                              # 新建未分配
    ASSIGNED = "ASSIGNED"                    # 已分配给Executor
    WORKING = "WORKING"                      # Executor在执行
    DONE_SUBMITTED = "DONE_SUBMITTED"        # Executor提交完成
    UNDER_REVIEW = "UNDER_REVIEW"            # Manager在验收中
    COMPLETE = "COMPLETE"                    # 验收通过
    NEEDS_FIX = "NEEDS_FIX"                  # 验收失败需修复


class Role(str, Enum):
    MANAGER = "manager"     # Claude — 调度器 + 验收器
    EXECUTOR = "executor"   # WorkBuddy — 编码器


# ─── 配置常量 ────────────────────────────────────────────────

QUEUE_FILE = Path(__file__).parent / "task_queue.json"
VERSION_FILE = Path(__file__).parent / ".task_daemon.version"
POLL_INTERVAL = 0.5       # 轮询间隔（秒）
LOCK_TIMEOUT = 5          # 文件锁超时（秒）

# ─── 初始化默认结构 ──────────────────────────────────────────

DEFAULT_QUEUE = {
    "version": 1,
    "agent_roles": {},
    "tasks": [],
    "last_modified": ""
}

def _init_queue_if_needed():
    """如果队列为空，初始化为默认结构"""
    if not QUEUE_FILE.exists() or QUEUE_FILE.stat().st_size == 0:
        now = datetime.now(timezone.utc).isoformat()
        data = dict(DEFAULT_QUEUE, last_modified=now)
        QUEUE_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        VERSION_FILE.write_text("0", encoding="utf-8")

# ─── 核心类 ──────────────────────────────────────────────────

class TaskDaemon:
    """多Agent任务守护进程

    用法:
        daemon = TaskDaemon(role="executor")
        daemon.start()           # 启动监听循环

        # 或在脚本模式下直接使用命令行参数
        python task_daemon.py --role manager start
        python task_daemon.py list
        python task_daemon.py status phase3-001
    """

    def __init__(self, role: Role):
        self.role = role
        self._running = False
        self._lock = threading.Lock()
        self._on_callbacks = {}  # event_name → list of callable
        _init_queue_if_needed()

    # ── JSON文件操作（带锁和原子写入） ──

    def _read_queue(self) -> dict:
        """读取任务队列，返回dict"""
        if not QUEUE_FILE.exists():
            return dict(DEFAULT_QUEUE)

        raw = QUEUE_FILE.read_text(encoding="utf-8")
        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            print(f"[WARN] task_queue.json 解析失败: {e}, 重新初始化")
            return dict(DEFAULT_QUEUE)

    def _write_queue(self, data: dict) -> None:
        """原子写入任务队列（先写.tmp再rename）"""
        now = datetime.now(timezone.utc).isoformat()
        data["last_modified"] = now
        tmp_file = QUEUE_FILE.with_suffix(".json.tmp")

        # 写临时文件
        tmp_file.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )

        # 原子重命名
        os.replace(str(tmp_file), str(QUEUE_FILE))

        # 递增版本号
        current_ver = "0"
        if VERSION_FILE.exists():
            current_ver = VERSION_FILE.read_text(encoding="utf-8").strip()
        VERSION_FILE.write_text(str(int(current_ver) + 1), encoding="utf-8")

    def _get_version(self) -> int:
        """读取当前队列版本"""
        try:
            return int(VERSION_FILE.read_text(encoding="utf-8").strip())
        except Exception:
            return 0

    # ── 事件系统 ──

    def on(self, event_pattern: str, callback=None):
        """注册事件回调

        事件名格式: "<task_id>:<STATUS>" 或 "*:<STATUS>" (通配符)
        示例: "phase3-001:DONE_SUBMITTED" 或 "*:NEEDS_FIX"

        用法:
            @daemon.on("phase3-001:DONE_SUBMITTED")
            def review(data):
                ...

            daemon.on("*:NEEDS_FIX", lambda data: print("Fix needed"))
        """
        def _wrap(fn):
            self._on_callbacks.setdefault(event_pattern, []).append(fn)
            return fn

        if callback is not None:
            return _wrap(callback)
        # 允许不加括号调用
        return _wrap

    def _emit(self, task_id: str, new_status: str, task_data: dict):
        """触发事件回调"""
        for pattern, callbacks in self._on_callbacks.items():
            pid, stat = pattern.split(":", 1)
            if stat == new_status and (pid == task_id or pid == "*"):
                for cb in callbacks:
                    try:
                        cb(task_data)
                    except Exception as e:
                        print(f"[ERROR] Callback error for {pattern}: {e}")

    # ── Task CRUD ──

    def add_task(
        self,
        task_id: str,
        title: str,
        source_file: str,
        assigned_to: Role = Role.EXECUTOR,
        depends_on: list = None,
        priority: int = 1,
        max_retries: int = 3
    ) -> dict:
        """添加新Task到队列"""
        with self._lock:
            q = self._read_queue()
            q["agent_roles"][str(self.role)] = self.role.value

            task = {
                "task_id": task_id,
                "title": title,
                "status": TaskStatus.NEW.value,
                "assigned_to": assigned_to.value,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "priority": priority,
                "depends_on": depends_on or [],
                "source_file": source_file,
                "result_file": f"tasks/done/task-{task_id}-done.json",
                "review_log": f"tasks/review_log/{task_id}-review.md",
                "fix_file": f"tasks/active/{task_id}-fix.md",
                "self_check_results": {},
                "notes": "",
                "max_retries": max_retries,
                "retry_count": 0,
                "error_message": ""
            }

            q["tasks"].append(task)
            self._write_queue(q)

            print(f"[MANAGER] Task {task_id} 已添加到队列 (状态: NEW)")
            return task

    def get_task(self, task_id: str) -> Optional[dict]:
        """查询某个Task的状态"""
        q = self._read_queue()
        for t in q["tasks"]:
            if t["task_id"] == task_id:
                return t
        return None

    def list_tasks(self) -> list:
        """列出所有Task"""
        q = self._read_queue()
        return q["tasks"]

    def update_status(self, task_id: str, new_status: str, **kwargs) -> Optional[dict]:
        """更新Task状态（仅Manager可用）"""
        if self.role != Role.MANAGER:
            raise PermissionError("只有Manager可以更新状态")

        with self._lock:
            q = self._read_queue()
            task = None

            for t in q["tasks"]:
                if t["task_id"] == task_id:
                    task = t
                    break

            if task is None:
                raise ValueError(f"Task {task_id} 不存在")

            old_status = task.get("status", "UNKNOWN")
            task["status"] = new_status
            task["updated_at"] = datetime.now(timezone.utc).isoformat()

            for k, v in kwargs.items():
                task[k] = v

            self._write_queue(q)
            self._emit(task_id, new_status, task)

            return task

    # ── Executor侧方法 ──

    def submit_result(self, task_id: str, self_check_results: dict, notes: str = "") -> bool:
        """Executor提交完成结果"""
        if self.role != Role.EXECUTOR:
            raise PermissionError("只有Executor可以提交结果")

        with self._lock:
            q = self._read_queue()
            task = None

            for t in q["tasks"]:
                if t["task_id"] == task_id:
                    task = t
                    break

            if task is None:
                return False

            old = task.get("status", "")
            if old not in (TaskStatus.WORKING.value, TaskStatus.NEEDS_FIX.value):
                raise ValueError(f"Task {task_id} 当前状态是 {old}，不能提交结果")

            task["status"] = TaskStatus.DONE_SUBMITTED.value
            task["updated_at"] = datetime.now(timezone.utc).isoformat()
            task["self_check_results"] = self_check_results
            task["notes"] = notes

            self._write_queue(q)
            self._emit(task_id, TaskStatus.DONE_SUBMITTED.value, task)

            return True

    # ── 主循环（持续监听） ──

    def start(self):
        """启动监听循环"""
        self._running = True
        last_ver = self._get_version()

        print(f"[{self.role.value.upper()}] Task Daemon 启动，监听队列变更...")
        print(f"{'─' * 60}")

        while self._running:
            try:
                current_ver = self._get_version()

                if current_ver != last_ver:
                    print(f"\n[{self.role.value.upper()}] 检测到队列变更 v{current_ver}")
                    self._process_changes(last_ver, current_ver)
                    last_ver = current_ver

                time.sleep(POLL_INTERVAL)

            except KeyboardInterrupt:
                print("\n[{AGENT}] 收到中断信号，停止监听")
                self._running = False

    def _process_changes(self, old_ver: int, new_ver: int) -> None:
        """处理版本变更期间的所有状态变化"""
        q = self._read_queue()
        tasks_changed = []

        for t in q["tasks"]:
            if t.get("_last_seen_ver", 0) < new_ver:
                tasks_changed.append(t)
                t["_last_seen_ver"] = new_ver

        if tasks_changed:
            self._handle_task_events(tasks_changed)

    def _handle_task_events(self, tasks: list) -> None:
        """根据当前Agent角色处理对应的状态变更"""
        for t in tasks:
            status = t.get("status", "")
            task_id = t["task_id"]

            # Manager需要处理的：
            if self.role == Role.MANAGER:
                if status == TaskStatus.DONE_SUBMITTED.value:
                    print(f"  ↳ [MANAGER] Task {task_id} 已完成，等待验收...")
                    # 触发验收钩子
                    self._emit(task_id, status, t)

            # Executor需要处理的：
            elif self.role == Role.EXECUTOR:
                if status == TaskStatus.ASSIGNED.value:
                    print(f"  ↳ [EXECUTOR] 收到新任务: {t['title']}")
                    self._emit(task_id, status, t)
                elif status == TaskStatus.NEEDS_FIX.value:
                    retry = t.get("retry_count", 0)
                    max_retry = t.get("max_retries", 3)
                    if retry >= max_retry:
                        print(f"  ↳ [EXECUTOR] Task {task_id} 达到最大重试次数({max_retry})")
                    else:
                        print(f"  ↳ [EXECUTOR] Task {task_id} 需修复 (第{retry + 1}/{max_retry}次)")
                    self._emit(task_id, status, t)

    def stop(self):
        """停止监听循环"""
        self._running = False


# ─── 命令行入口 ──────────────────────────────────────────────

def main():
    import argparse

    parser = argparse.ArgumentParser(description="Task Daemon - Multi-Agent Task Queue")
    sub = parser.add_subparsers(dest="command")

    # start
    sp_start = sub.add_parser("start", help="Start listening daemon")
    sp_start.add_argument("--role", required=True, choices=["manager", "executor"])
    sp_start.add_argument("--once", action="store_true", help="只处理一次然后退出（不持续监听）")

    # list
    sub.add_parser("list", help="List all tasks")

    # status
    sp_status = sub.add_parser("status", help="Show task status")
    sp_status.add_argument("task_id", nargs="?")

    # add
    sp_add = sub.add_parser("add", help="Add a new task")
    sp_add.add_argument("--task-id", required=True)
    sp_add.add_argument("--title", required=True)
    sp_add.add_argument("--source-file", required=True)
    sp_add.add_argument("--depends-on", nargs="*", default=[])

    args = parser.parse_args()

    if args.command == "start":
        daemon = TaskDaemon(Role(args.role))
        if args.once:
            # 只处理一次
            last_ver = daemon._get_version()
            time.sleep(POLL_INTERVAL * 2)
            current_ver = daemon._get_version()
            if current_ver > last_ver:
                daemon._process_changes(last_ver, current_ver)
            else:
                print(f"[{args.role.upper()}] No changes detected.")
        else:
            daemon.start()

    elif args.command == "list":
        _init_queue_if_needed()
        d = TaskDaemon(Role.MANAGER)
        tasks = d.list_tasks()

        if not tasks:
            print("队列是空的。使用 `python task_daemon.py add ...` 添加任务。")
            return

        for t in tasks:
            icon = {"COMPLETE": "✅", "UNDER_REVIEW": "🔍", "DONE_SUBMITTED": "📦",
                    "NEEDS_FIX": "❌", "WORKING": "⚙️", "ASSIGNED": "📨", "NEW": "🆕"}
            status_icon = icon.get(t["status"], "❓")
            print(f"{status_icon} [{t['task_id']}] {t['title']} ({t['status']})")

    elif args.command == "status":
        _init_queue_if_needed()
        tid = getattr(args, 'task_id', None)
        d = TaskDaemon(Role.MANAGER)

        if tid:
            t = d.get_task(tid)
            if t:
                print(json.dumps(t, indent=2, ensure_ascii=False))
            else:
                print(f"Task {tid} 不存在")
        else:
            print("用法: python task_daemon.py status <task_id>")
            print("提示: 用 'list' 查看ID列表")

    elif args.command == "add":
        _init_queue_if_needed()
        d = TaskDaemon(Role.MANAGER)
        d.add_task(
            task_id=args.task_id,
            title=args.title,
            source_file=args.source_file,
            depends_on=args.depends_on or []
        )

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
