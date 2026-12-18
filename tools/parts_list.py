#!/usr/bin/env python3
"""要料清单命令行：draft / check / export。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.parts_check import check_parts
from core.parts_draft import draft_parts, load_rules
from core.parts_export import draft_to_csv
from core.parts_library import load_library


def _read_json(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _lib(args) -> str:
    path = args.lib or os.environ.get("ELECTRICAL_PARTS_LIB_DIR") or ""
    if not path:
        raise SystemExit("未指定器件库。请传 --lib，或设置 ELECTRICAL_PARTS_LIB_DIR")
    return path


def _rules(args):
    path = args.rules or os.environ.get("ELECTRICAL_PARTS_RULES_PATH") or None
    return load_rules(path)


def cmd_draft(args) -> int:
    flow = _read_json(args.flow)
    resolutions = _read_json(args.resolutions) if args.resolutions else None
    library = load_library(_lib(args))
    draft = draft_parts(flow, library, _rules(args), resolutions)
    text = json.dumps(draft, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


def cmd_check(args) -> int:
    draft = _read_json(args.draft)
    library = load_library(_lib(args))
    report = check_parts(draft, library, _rules(args))
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if report.get("ok") else 1


def cmd_export(args) -> int:
    if args.draft:
        draft = _read_json(args.draft)
    elif args.flow:
        resolutions = _read_json(args.resolutions) if args.resolutions else None
        library = load_library(_lib(args))
        draft = draft_parts(_read_json(args.flow), library, _rules(args), resolutions)
    else:
        raise SystemExit("export 需要 --draft 或 --flow")
    csv_text = draft_to_csv(draft)
    if args.output:
        Path(args.output).write_text(csv_text, encoding="utf-8")
    else:
        sys.stdout.write(csv_text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="要料清单打底、硬校验与导出")
    parser.add_argument("--lib", help="器件库目录或文件")
    parser.add_argument("--rules", help="规则包 JSON，默认 core/parts_rules.default.json")
    sub = parser.add_subparsers(dest="command", required=True)

    draft = sub.add_parser("draft", help="按流程图打底")
    draft.add_argument("--flow", required=True)
    draft.add_argument("--resolutions")
    draft.add_argument("-o", "--output")

    check = sub.add_parser("check", help="硬校验打底结果")
    check.add_argument("--draft", required=True)
    check.add_argument("-o", "--output")

    export = sub.add_parser("export", help="导出 UTF-8 BOM CSV")
    export.add_argument("--draft")
    export.add_argument("--flow")
    export.add_argument("--resolutions")
    export.add_argument("-o", "--output")

    args = parser.parse_args(argv)
    if args.command == "draft":
        return cmd_draft(args)
    if args.command == "check":
        return cmd_check(args)
    return cmd_export(args)


if __name__ == "__main__":
    raise SystemExit(main())
