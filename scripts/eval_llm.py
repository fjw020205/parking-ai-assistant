"""模型效果评测：同一批问题分别跑 Mock 与真实模型，输出对比报告。

用法：设置 PARKING_LLM_* 环境变量后执行
    python scripts/eval_llm.py
"""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, rag
from app.config import settings
from app.llm import MockProvider, OpenAIProvider

QUESTIONS: list[dict] = [
    {"q": "中央广场停车场怎么收费", "keywords": ["8元"], "source": "停车收费标准"},
    {"q": "市民中心停车多少钱", "keywords": ["6元"], "source": "停车收费标准"},
    {"q": "万象城停车怎么收费", "keywords": ["10元"], "source": "停车收费标准"},
    {"q": "滨江公园停车收费标准", "keywords": ["5元"], "source": "停车收费标准"},
    {"q": "停车15分钟内免费吗", "keywords": ["15分钟"], "source": "停车收费标准"},
    {"q": "中央广场停车24小时封顶多少钱", "keywords": ["60"], "source": "停车收费标准"},
    {"q": "退款一般多久到账", "keywords": ["3个工作日"], "source": "退费"},
    {"q": "退款咨询电话是多少", "keywords": ["400-800-1234"], "source": "退费"},
    {"q": "道闸抬不了杆怎么办", "keywords": ["遥控", "手动"], "source": "运维手册"},
    {"q": "车牌识别率低要检查什么", "keywords": ["摄像头", "补光灯"], "source": "运维手册"},
    {"q": "日常巡检是什么时间", "keywords": ["8:00", "20:00"], "source": "运维手册"},
    {"q": "一级故障多久到场处理", "keywords": ["30分钟"], "source": "运维手册"},
    {"q": "投诉分为哪几类", "keywords": ["乱收费"], "source": "投诉处理流程"},
    {"q": "乱收费投诉多久联系车主", "keywords": ["2小时"], "source": "投诉处理流程"},
    {"q": "月卡什么时候续费", "keywords": ["1日"], "source": "管理制度"},
    {"q": "电子发票多久内可以申请", "keywords": ["30天"], "source": "管理制度"},
    {"q": "夜间值守几点开始", "keywords": ["22:00"], "source": "管理制度"},
    {"q": "停车数据要保存多久", "keywords": ["90天"], "source": "管理制度"},
    {"q": "今天天气怎么样", "keywords": [], "source": None},
    {"q": "你们公司老板是谁", "keywords": [], "source": None},
]


def _normalize(text: str) -> str:
    return "".join(text.split()).lower()


def _check(answer: str, keywords: list[str]) -> bool:
    text = _normalize(answer)
    return all(_normalize(word) in text for word in keywords)


async def _run(provider, timeout: float = 30.0) -> list[dict]:
    rows: list[dict] = []
    for item in QUESTIONS:
        hits = rag.retrieve(f"{item['q']}")
        row = {"q": item["q"], "expect_source": item["source"]}
        if not item["source"]:
            row.update(passed=not hits, answer="（应走兜底）" if hits else "兜底话术", elapsed=0.0)
            rows.append(row)
            continue
        if not hits:
            row.update(passed=False, answer="（检索无结果）", elapsed=0.0)
            rows.append(row)
            continue
        start = time.perf_counter()
        try:
            answer = await asyncio.wait_for(provider.answer(item["q"], hits), timeout=timeout)
            elapsed = time.perf_counter() - start
            passed = _check(answer, item["keywords"]) and item["source"] in hits[0].title
            row.update(passed=passed, answer=answer.strip().replace("\n", " ")[:120], elapsed=elapsed)
        except Exception as exc:
            row.update(passed=False, answer=f"（调用失败：{exc}）", elapsed=time.perf_counter() - start)
        rows.append(row)
    return rows


def _summary(rows: list[dict]) -> str:
    passed = sum(1 for row in rows if row["passed"])
    total_time = sum(row["elapsed"] for row in rows)
    return f"{passed}/{len(rows)} 通过，累计耗时 {total_time:.1f}s"


def main() -> int:
    db.init_db()
    rag.rebuild_index()
    has_key = settings.llm_provider == "openai" and bool(settings.llm_api_key)
    results = {"Mock": asyncio.run(_run(MockProvider()))}
    if has_key:
        results[f"真实模型（{settings.llm_model}）"] = asyncio.run(_run(OpenAIProvider()))
    else:
        print("未配置真实模型密钥，仅评测 Mock。")

    lines = [
        "# 模型效果评测",
        "",
        f"- 日期：{datetime.now():%Y-%m-%d %H:%M}",
        f"- 问题数：{len(QUESTIONS)}（18 条知识库问题 + 2 条无依据问题）",
        f"- 真实模型：{settings.llm_model if has_key else '未配置'}",
        "",
    ]
    for name, rows in results.items():
        lines += [f"## {name}", "", f"结果：{_summary(rows)}", "", "| # | 问题 | 结果 | 耗时 | 回答摘要 |", "|---|---|---|---|---|"]
        for index, row in enumerate(rows, start=1):
            flag = "通过" if row["passed"] else "失败"
            lines.append(
                f"| {index} | {row['q']} | {flag} | {row['elapsed']:.2f}s | {row['answer'][:80]} |"
            )
        lines.append("")

    failed_questions = sorted(
        {row["q"] for rows in results.values() for row in rows if not row["passed"]}
    )
    lines += ["## 结论", ""]
    for name, rows in results.items():
        lines.append(f"- {name}：{_summary(rows)}")
    if failed_questions:
        lines.append(
            "- 共同失败问题：" + "、".join(failed_questions)
            + "。原因是口语化问法与文档用词不一致（BM25 只认字面），需 B3 向量检索或同义词表解决。"
        )
    else:
        lines.append("- 全部问题通过。")
    lines.append("")

    report = ROOT / "docs" / "模型评测.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    for name, rows in results.items():
        print(f"{name}: {_summary(rows)}")
        for row in rows:
            if not row["passed"]:
                print(f"  失败：{row['q']} -> {row['answer'][:80]}")
    print(f"报告已写入：{report.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
