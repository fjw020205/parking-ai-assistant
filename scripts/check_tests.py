"""静态检查与单元测试：任一失败即返回非零退出码。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMANDS = (
    ("代码风格检查", [sys.executable, "-m", "ruff", "check", "app", "scripts", "tests", "parking_assistant.py"]),
    ("单元测试", [sys.executable, "-m", "pytest", "tests", "-q"]),
)


def main() -> int:
    failed: list[str] = []
    for label, command in COMMANDS:
        print(f"\n== {label} ==\n$ {' '.join(command)}", flush=True)
        result = subprocess.run(command, check=False, cwd=ROOT)
        if result.returncode != 0:
            failed.append(label)

    if failed:
        print(f"\n检查未通过：{'、'.join(failed)}")
        return 1
    print("\n检查通过：风格检查与单元测试全绿。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
