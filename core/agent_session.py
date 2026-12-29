"""要料会话：启动、接入、环节推进、提问回复和交接。"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from core.agent_stages import (
    build_handoff,
    compact_flow,
    next_stage_id,
    stage_info,
)
from core.agent_task import build_task, plain_brief
from core.data_store import assemble_project
from core.parts_check import check_parts
from core.parts_draft import draft_parts, load_rules
from core.parts_export import draft_to_csv
from core.parts_library import load_library

ROOT = Path(__file__).resolve().parents[1]
LOCK = threading.Lock()
WINDOWS_LIB = Path(r"D:\OneDrive\飞的知识库\参考\电气\常用元器件清单")
FIXTURE_LIB = ROOT / "tests" / "fixtures" / "parts_library"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def agent_dir() -> Path:
    raw = os.environ.get("ELECTRICAL_AGENT_DIR")
    path = Path(raw) if raw else ROOT / "data" / "agent"
    path.mkdir(parents=True, exist_ok=True)
    return path


def session_path() -> Path:
    return agent_dir() / "session.json"


def resolve_lib_dir(explicit: Optional[str] = None) -> str:
    candidates = [
        explicit,
        os.environ.get("ELECTRICAL_PARTS_LIB_DIR"),
        str(WINDOWS_LIB) if WINDOWS_LIB.exists() else None,
        str(FIXTURE_LIB) if FIXTURE_LIB.exists() else None,
    ]
    for item in candidates:
        if item and Path(item).exists():
            return str(Path(item))
    raise FileNotFoundError("未找到器件库。请设置 ELECTRICAL_PARTS_LIB_DIR，或在启动时指定路径")


def _empty_session() -> dict[str, Any]:
    return {
        "session_id": "",
        "status": "idle",
        "mode": "",
        "agent_name": "",
        "stage": 0,
        "conversation_id": "",
        "waiting_for_reply": False,
        "context_surface": "system",
        "lib_dir": "",
        "flow": {},
        "handoff": {},
        "resolutions": [],
        "outputs": {},
        "open_questions": [],
        "user_replies": [],
        "transcript": [],
        "result_paths": {},
        "launch": {},
        "task": {},
        "updated_at": "",
    }


def load_session() -> dict[str, Any]:
    path = session_path()
    if not path.exists():
        return _empty_session()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_session()
    if not isinstance(data, dict):
        return _empty_session()
    base = _empty_session()
    base.update(data)
    return base


def save_session(session: dict[str, Any]) -> dict[str, Any]:
    session["updated_at"] = _now()
    session_path().write_text(json.dumps(session, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return session


def _log(session: dict[str, Any], kind: str, title: str, detail: Any = None) -> None:
    session.setdefault("transcript", []).append({
        "at": _now(),
        "stage": session.get("stage"),
        "conversation_id": session.get("conversation_id"),
        "kind": kind,
        "title": title,
        "detail": detail,
    })
    if len(session["transcript"]) > 200:
        session["transcript"] = session["transcript"][-200:]


def _library_catalog(lib_dir: str) -> dict[str, Any]:
    library = load_library(lib_dir)
    catalog = [
        {"code": part.code, "name": part.name, "model": part.model, "category": part.category}
        for part in library.parts
    ]
    return {
        "lib_dir": lib_dir,
        "part_count": len(catalog),
        "warnings": library.warnings,
        "catalog": catalog,
    }


def _flow_from_payload(payload: dict[str, Any]) -> Any:
    if payload.get("flow") is not None:
        return payload.get("flow")
    if payload.get("nodes") is not None:
        return payload.get("nodes")
    return assemble_project()


def _new_conversation(session: dict[str, Any]) -> None:
    session["conversation_id"] = uuid.uuid4().hex[:12]
    session["user_replies"] = []
    session["waiting_for_reply"] = False


def public_status(session: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    session = session or load_session()
    info = stage_info(int(session.get("stage") or 0))
    return {
        "session_id": session.get("session_id"),
        "status": session.get("status"),
        "mode": session.get("mode"),
        "agent_name": session.get("agent_name"),
        "stage": session.get("stage"),
        "stage_name": info["name"],
        "stage_key": info["key"],
        "actor": info["actor"],
        "conversation_id": session.get("conversation_id"),
        "waiting_for_reply": bool(session.get("waiting_for_reply")),
        "context_surface": session.get("context_surface") or "system",
        "lib_dir": session.get("lib_dir"),
        "result_paths": session.get("result_paths") or {},
        "handoff": session.get("handoff") or {},
        "open_questions": session.get("open_questions") or [],
        "launch": session.get("launch") or {},
        "task": session.get("task") or {},
        "brief": plain_brief(session),
        "updated_at": session.get("updated_at"),
        "transcript": session.get("transcript") or [],
    }


def refresh_task(session: dict[str, Any]) -> dict[str, Any]:
    session["task"] = build_task(session)
    return session["task"]


def save_task_files(session: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    session = session or load_session()
    task = refresh_task(session)
    work = agent_dir()
    (work / "current_task.json").write_text(
        json.dumps(task, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    from core.agent_task import task_prompt
    (work / "current_task.txt").write_text(task_prompt(task) + "\n", encoding="utf-8")
    save_session(session)
    return task


def record_agent_output(launch: dict[str, Any], text: Optional[str]) -> dict[str, Any]:
    with LOCK:
        session = load_session()
        if launch:
            session["launch"] = {key: value for key, value in launch.items() if key != "_proc"}
        if text:
            _log(session, "agent", "Agent 输出", text)
        elif launch:
            _log(session, "launch", "本机 Agent 启动结果", "\n".join(plain_brief(session)))
        save_session(session)
        return public_status(session)


def _resume_local_agent() -> None:
    from core.agent_launch import resume_local_agent_work
    resume_local_agent_work()


def stage_context(session: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    session = session or load_session()
    if session.get("status") == "idle" or not session.get("session_id"):
        raise RuntimeError("还没有要料会话。请先在软件里启动，或调用 attach 自动接入")
    info = stage_info(int(session.get("stage") or 0))
    lib_dir = session.get("lib_dir") or resolve_lib_dir()
    context = {
        "session_id": session.get("session_id"),
        "conversation_id": session.get("conversation_id"),
        "stage": info,
        "status": session.get("status"),
        "waiting_for_reply": bool(session.get("waiting_for_reply")),
        "rules": info.get("rules") or [],
        "flow": compact_flow(session.get("flow")),
        "library": _library_catalog(lib_dir),
        "handoff": session.get("handoff") or {},
        "open_questions": session.get("open_questions") or [],
        "user_replies": session.get("user_replies") or [],
        "result_paths": session.get("result_paths") or {},
        "lib_dir": lib_dir,
        "task": refresh_task(session),
        "instruction": (
            f"当前是第 {info['id']} 步「{info['name']}」。"
            "只按本环节规则工作。需要资料时继续调用工具，不要让用户手写提示词。"
        ),
    }
    _log(session, "read", "Agent 读取当前环节上下文", {
        "stage": info["id"],
        "node_count": context["flow"]["node_count"],
        "part_count": context["library"]["part_count"],
        "handoff_keys": sorted((session.get("handoff") or {}).keys()),
    })
    save_session(session)
    return context


def start_session(payload: Optional[dict[str, Any]] = None, *, attach: bool = False) -> dict[str, Any]:
    payload = payload or {}
    with LOCK:
        current = load_session()
        if attach and current.get("session_id") and current.get("status") not in ("idle", "done"):
            current["mode"] = current.get("mode") or "attach"
            if payload.get("agent_name"):
                current["agent_name"] = payload.get("agent_name")
            _log(current, "attach", "Agent 主动接入，从当前环节继续", {
                "stage": current.get("stage"),
                "status": current.get("status"),
            })
            refresh_task(current)
            save_session(current)
            save_task_files(current)
            return public_status(current)

        lib_dir = resolve_lib_dir(payload.get("lib_dir"))
        flow = _flow_from_payload(payload)
        session = _empty_session()
        session["session_id"] = uuid.uuid4().hex[:12]
        session["status"] = "waiting_agent"
        session["mode"] = "attach" if attach else (payload.get("mode") or "api")
        session["agent_name"] = payload.get("agent_name") or ("attach" if attach else "api")
        session["stage"] = 1
        session["lib_dir"] = lib_dir
        session["flow"] = flow if isinstance(flow, (dict, list)) else assemble_project()
        session["context_surface"] = payload.get("context_surface") or "system"
        session["launch"] = payload.get("launch") if isinstance(payload.get("launch"), dict) else {}
        _new_conversation(session)
        _log(session, "start", "开始要料工作", {
            "mode": session["mode"],
            "agent_name": session["agent_name"],
            "lib_dir": lib_dir,
            "attach": attach,
        })
        refresh_task(session)
        _log(session, "task", "当前环节任务", "\n".join(plain_brief(session)))
        save_session(session)
        _run_script_if_needed(session)
        refresh_task(session)
        save_session(session)
        save_task_files(session)
        return public_status(session)


def attach_session(payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    payload = dict(payload or {})
    payload.setdefault("mode", "attach")
    status = start_session(payload, attach=True)
    session = load_session()
    context = stage_context(session)
    status = public_status(load_session())
    status["context"] = context
    status["task"] = context.get("task") or session.get("task") or build_task(session)
    return status


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _run_script_if_needed(session: dict[str, Any]) -> None:
    while stage_info(int(session.get("stage") or 0)).get("actor") == "script":
        stage_id = int(session["stage"])
        work = agent_dir() / session["session_id"]
        work.mkdir(parents=True, exist_ok=True)
        library = load_library(session["lib_dir"])
        rules = load_rules()
        if stage_id == 2:
            draft = draft_parts(session.get("flow"), library, rules, session.get("resolutions") or None)
            draft_path = work / "draft.json"
            _write_json(draft_path, draft)
            session.setdefault("outputs", {})["draft"] = draft
            session.setdefault("outputs", {})["io"] = draft.get("io")
            session.setdefault("result_paths", {})["draft"] = str(draft_path)
            session["open_questions"] = [
                {"id": item.get("id"), "text": item.get("question")}
                for item in (draft.get("pending_decisions") or [])
                if isinstance(item, dict)
            ]
            _log(session, "script", "脚本打底完成", {
                "pending": len(draft.get("pending_decisions") or []),
                "lines": len(draft.get("lines") or []),
                "path": str(draft_path),
            })
        elif stage_id == 4:
            draft = draft_parts(session.get("flow"), library, rules, session.get("resolutions") or None)
            report = check_parts(draft, library, rules)
            csv_text = draft_to_csv(draft)
            draft_path = work / "draft.json"
            check_path = work / "check.json"
            csv_path = work / "parts_list.csv"
            _write_json(draft_path, draft)
            _write_json(check_path, report)
            csv_path.write_text(csv_text, encoding="utf-8")
            session.setdefault("outputs", {})["draft"] = draft
            session["outputs"]["check"] = report
            session["result_paths"]["draft"] = str(draft_path)
            session["result_paths"]["check"] = str(check_path)
            session["result_paths"]["csv"] = str(csv_path)
            session["open_questions"] = [
                {"id": item.get("id"), "text": item.get("question")}
                for item in (draft.get("pending_decisions") or [])
                if isinstance(item, dict)
            ]
            _log(session, "script", "硬校验并导出完成", {
                "ok": report.get("ok"),
                "csv": str(csv_path),
            })
        session["handoff"] = build_handoff(session)
        session["stage"] = next_stage_id(stage_id)
        if session["stage"] > 5:
            session["status"] = "done"
            session["waiting_for_reply"] = False
            break
        _new_conversation(session)
        session["status"] = "waiting_agent"
        refresh_task(session)
        _log(session, "handoff", "进入下一环节，已开新对话", {
            "stage": session["stage"],
            "handoff": session["handoff"],
        })
        _log(session, "task", "当前环节任务", "\n".join(plain_brief(session)))


def ask_user(question: str, payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    payload = payload or {}
    with LOCK:
        session = load_session()
        if not session.get("session_id"):
            raise RuntimeError("还没有要料会话")
        text = (question or payload.get("question") or "").strip()
        if not text:
            raise ValueError("问题不能为空")
        item = {"id": uuid.uuid4().hex[:8], "text": text, "stage": session.get("stage")}
        session.setdefault("open_questions", []).append(item)
        session["waiting_for_reply"] = True
        session["status"] = "waiting_user"
        _log(session, "question", "Agent 提问", item)
        save_session(session)
        return public_status(session)


def reply_user(text: str) -> dict[str, Any]:
    with LOCK:
        session = load_session()
        if not session.get("session_id"):
            raise RuntimeError("还没有要料会话")
        reply = (text or "").strip()
        if not reply:
            raise ValueError("回复不能为空")
        item = {"at": _now(), "text": reply, "stage": session.get("stage")}
        session.setdefault("user_replies", []).append(item)
        session["waiting_for_reply"] = False
        session["status"] = "waiting_agent"
        _log(session, "reply", "用户回复", item)
        refresh_task(session)
        save_session(session)
        status = public_status(session)
    _resume_local_agent()
    return status


def submit_output(payload: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        session = load_session()
        if not session.get("session_id"):
            raise RuntimeError("还没有要料会话")
        info = stage_info(int(session.get("stage") or 0))
        if info.get("actor") != "agent":
            raise RuntimeError("当前环节由程序执行，不接受 Agent 提交")
        if session.get("waiting_for_reply"):
            raise RuntimeError("正在等待用户回复，还不能提交本环节")
        output = payload.get("output") if isinstance(payload.get("output"), dict) else payload
        _log(session, "output", "Agent 提交本环节结果", output)
        if info["id"] == 1:
            findings = output.get("findings") if isinstance(output.get("findings"), list) else []
            questions = output.get("questions") if isinstance(output.get("questions"), list) else []
            session.setdefault("outputs", {})["findings"] = findings
            if questions and not output.get("complete", True):
                session["open_questions"] = [{"id": uuid.uuid4().hex[:8], "text": str(q)} for q in questions]
                session["waiting_for_reply"] = True
                session["status"] = "waiting_user"
                refresh_task(session)
                save_session(session)
                return public_status(session)
        elif info["id"] == 3:
            resolutions = output.get("resolutions") if isinstance(output.get("resolutions"), list) else []
            session["resolutions"] = [item for item in resolutions if isinstance(item, dict)]
            questions = output.get("questions") if isinstance(output.get("questions"), list) else []
            if questions and not output.get("complete", True):
                session["open_questions"] = [{"id": uuid.uuid4().hex[:8], "text": str(q)} for q in questions]
                session["waiting_for_reply"] = True
                session["status"] = "waiting_user"
                refresh_task(session)
                save_session(session)
                return public_status(session)
        elif info["id"] == 5:
            session.setdefault("outputs", {})["review"] = {
                "summary": output.get("summary") or output.get("review") or "",
                "system_suggestions": output.get("system_suggestions") or [],
                "accepted": bool(output.get("accepted", True)),
            }
        session["handoff"] = build_handoff(session)
        session["stage"] = next_stage_id(info["id"])
        if session["stage"] > 5:
            session["status"] = "done"
            session["waiting_for_reply"] = False
            _log(session, "done", "要料闭环完成", session.get("result_paths"))
            refresh_task(session)
            save_session(session)
            return public_status(session)
        _new_conversation(session)
        session["status"] = "waiting_agent"
        refresh_task(session)
        _log(session, "handoff", "进入下一环节，已开新对话", {
            "stage": session["stage"],
            "handoff": session["handoff"],
        })
        _log(session, "task", "当前环节任务", "\n".join(plain_brief(session)))
        _run_script_if_needed(session)
        refresh_task(session)
        save_session(session)
        save_task_files(session)
        status = public_status(session)
    _resume_local_agent()
    return status


def search_parts(query: str, lib_dir: Optional[str] = None) -> dict[str, Any]:
    session = load_session()
    path = lib_dir or session.get("lib_dir") or resolve_lib_dir()
    library = load_library(path)
    needle = (query or "").strip().lower()
    hits = []
    for part in library.parts:
        blob = " ".join([part.code, part.name, part.model, part.category, part.notes]).lower()
        if not needle or needle in blob:
            hits.append({"code": part.code, "name": part.name, "model": part.model, "category": part.category})
        if len(hits) >= 30:
            break
    with LOCK:
        session = load_session()
        if session.get("session_id"):
            _log(session, "read", "Agent 检索器件库", {"query": query, "hits": len(hits)})
            save_session(session)
    return {"query": query, "hits": hits}


def record_launch(launch: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        session = load_session()
        session["launch"] = {key: value for key, value in launch.items() if key != "_proc"}
        if launch.get("context_surface"):
            session["context_surface"] = launch["context_surface"]
        refresh_task(session)
        _log(session, "launch", "尝试启动本机 Agent", "\n".join(plain_brief(session)))
        save_session(session)
        save_task_files(session)
        return public_status(session)
