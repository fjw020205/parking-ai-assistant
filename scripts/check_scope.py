"""越界检查：比对最近改动文件与 spec.md 各任务卡声明的允许改动范围。"""

from __future__ import annotations

import argparse
import fnmatch
import re
import sys
from datetime import datetime, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "spec.md"
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".trae-html-share-packages",
    "node_modules",
    "data",
}
ALLOWED_LINE = re.compile(r"^-\s*允许改动：(?P<body>.+)$")


def load_scope() -> list[str]:
    if not SPEC.exists():
        print("缺少 spec.md，无法读取任务卡范围。")
        return []
    allowed: list[str] = []
    for line in SPEC.read_text(encoding="utf-8").splitlines():
        match = ALLOWED_LINE.match(line.strip())
        if not match:
            continue
        for part in re.split(r"[、,，]", match.group("body")):
            item = part.strip().strip("`").strip().rstrip("。；;").strip()
            if item:
                allowed.append(item)
    return allowed


def in_scope(relative: str, allowed: list[str]) -> bool:
    relative = relative.replace("\\", "/")
    for item in allowed:
        item = item.replace("\\", "/").rstrip("/")
        if relative == item or relative.startswith(item + "/"):
            return True
        if fnmatch.fnmatch(relative, item):
            return True
    return False


def changed_files(since: float) -> list[str]:
    result: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        parts = path.relative_to(ROOT).parts
        if any(part in SKIP_DIRS for part in parts[:-1]):
            continue
        if path.stat().st_mtime >= since:
            result.append(str(path.relative_to(ROOT)))
    return sorted(result)


def main() -> int:
    parser = argparse.ArgumentParser(description="检查改动是否落在任务卡声明的范围内")
    parser.add_argument(
        "--since",
        help="起始时间，格式 YYYY-MM-DD HH:MM:SS；默认今天 00:00:00",
    )
    args = parser.parse_args()

    if args.since:
        since = datetime.strptime(args.since, "%Y-%m-%d %H:%M:%S").timestamp()
    else:
        since = datetime.combine(datetime.now().date(), time.min).timestamp()

    allowed = load_scope()
    if not allowed:
        return 1

    files = changed_files(since)
    violations = [item for item in files if not in_scope(item, allowed)]

    print(f"范围：{datetime.fromtimestamp(since):%Y-%m-%d %H:%M:%S} 之后修改的文件，共 {len(files)} 个")
    for item in files:
        print(f"  {'越界' if item in violations else '范围内'}  {item}")

    if violations:
        print(f"\n越界检查未通过：{len(violations)} 个文件不在任务卡声明范围内。")
        return 1
    print("\n越界检查通过：所有改动都在任务卡声明范围内。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
