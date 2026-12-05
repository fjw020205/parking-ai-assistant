"""提交前密钥扫描：发现疑似密钥、令牌、口令时返回非零退出码。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "data",
}
SCAN_SUFFIX = {
    ".py", ".js", ".html", ".css", ".md", ".txt", ".json", ".toml",
    ".yml", ".yaml", ".ini", ".cfg", ".sh", ".ps1",
}
# 文档与示例中允许出现的占位值
PLACEHOLDERS = {
    "demo2026", "test-code", "test-key", "test-token", "changeme",
    "your-key", "your-key-here", "xxxx", "******",
}

PATTERNS = (
    ("OpenAI 风格密钥", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("AWS AccessKey", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("GitHub Token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("私钥文件头", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    (
        "疑似口令赋值",
        re.compile(
            r"(?i)(?<![A-Za-z0-9])(password|passwd|secret|api[_-]?key|access[_-]?code)\s*[:=]\s*['\"]([^'\"]{4,})['\"]"
        ),
    ),
)


def _is_placeholder(value: str) -> bool:
    lowered = value.lower()
    return (
        lowered in PLACEHOLDERS
        or value.startswith("<")
        or any(word in value for word in ("改成", "替换", "示例", "占位"))
    )


def _scan_file(path: Path) -> list[tuple[int, str]]:
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError as exc:
        return [(0, f"读取失败：{exc}")]
    problems: list[tuple[int, str]] = []
    for number, line in enumerate(lines, start=1):
        for label, pattern in PATTERNS:
            match = pattern.search(line)
            if not match:
                continue
            value = match.group(2) if pattern.groups >= 2 else match.group(0)
            if _is_placeholder(value):
                continue
            problems.append((number, f"{label}：{value[:16]}"))
    return problems


def _iter_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts[:-1]):
            continue
        if path.suffix.lower() in SCAN_SUFFIX:
            files.append(path)
    return files


def main() -> int:
    hits = 0
    for path in _iter_files():
        for number, detail in _scan_file(path):
            hits += 1
            print(f"{path.relative_to(ROOT)}:{number} {detail}")
    if hits:
        print(f"\n密钥扫描未通过：发现 {hits} 处疑似敏感信息。")
        return 1
    print("密钥扫描通过：未发现密钥、令牌或口令硬编码。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
