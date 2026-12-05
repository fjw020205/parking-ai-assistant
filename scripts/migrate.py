"""数据库迁移命令行：python scripts/migrate.py [--status | --up] [--no-backup]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import migrations


def main() -> int:
    parser = argparse.ArgumentParser(description="SQLite 表结构迁移")
    parser.add_argument("--status", action="store_true", help="查看当前版本与待执行迁移（默认行为）")
    parser.add_argument("--up", action="store_true", help="执行全部待应用迁移")
    parser.add_argument("--no-backup", action="store_true", help="执行前不备份（不推荐）")
    args = parser.parse_args()

    if args.up:
        result = migrations.apply(backup=not args.no_backup)
    else:
        result = migrations.status()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
