"""停车场基础数据与名称匹配。"""

from __future__ import annotations

LOTS: list[dict] = [
    {"name": "中央广场停车场", "aliases": ["中央广场停车场", "中央广场"], "hourly_rate": 8.0},
    {"name": "市民中心地下停车场", "aliases": ["市民中心地下停车场", "市民中心"], "hourly_rate": 6.0},
    {"name": "万象城停车场", "aliases": ["万象城停车场", "万象城"], "hourly_rate": 10.0},
    {"name": "滨江公园停车场", "aliases": ["滨江公园停车场", "滨江公园"], "hourly_rate": 5.0},
]

LOT_NAMES = [item["name"] for item in LOTS]


def match_lots(text: str) -> list[str]:
    """返回文本中提到的停车场（按标准名去重，保持出现顺序）。"""
    found: list[str] = []
    for lot in LOTS:
        if any(alias in text for alias in lot["aliases"]) and lot["name"] not in found:
            found.append(lot["name"])
    return found


def lot_names_text() -> str:
    return "、".join(LOT_NAMES)
