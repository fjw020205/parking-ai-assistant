"""一键执行三条自动检查：密钥扫描、越界检查、风格检查与单元测试。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKS = (
    ("密钥扫描", "check_secrets.py"),
    ("越界检查", "check_scope.py"),
    ("风格检查与单元测试", "check_tests.py"),
)


def main() -> int:
    failed: list[str] = []
    for label, script in CHECKS:
        print(f"\n===== {label} =====", flush=True)
        result = subprocess.run([sys.executable, str(ROOT / "scripts" / script)], check=False, cwd=ROOT)
        if result.returncode != 0:
            failed.append(label)

    print("\n===== 汇总 =====")
    if failed:
        print(f"未通过：{'、'.join(failed)}")
        return 1
    print("全部通过：密钥扫描、越界检查、风格检查与单元测试。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
