"""A7 20 并发混合压测（真实模型口径）。

用法示例：
    python scripts/load_test.py --pid <uvicorn-pid> --mcp-pid <mcp-pid>

默认压 127.0.0.1:8001，20 并发 × 60 秒，四场景混合
（知识库 40% / MCP 工具 20% / 投诉写库 10% / 列表读取 30%）。
T+30 秒停 MCP 15 秒，验证降级与恢复；结果以 JSON 打印，可加 --json 落盘。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import socket
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
SCENARIO_WEIGHTS = (("kb", 0.40), ("tool", 0.20), ("complaint", 0.10), ("list", 0.30))
KB_QUESTIONS = (
    "中央广场停车场怎么收费",
    "月卡怎么办理",
    "退钱要等几天",
    "停车超时了怎么计费",
    "发票怎么开",
)
TOOL_QUESTIONS = (
    "中央广场还有多少空位",
    "今天营收多少",
    "滨江路停车场还有多少空位",
)
LIST_PATHS = ("/api/sessions", "/api/tickets?page=1", "/api/audit?limit=200")
MCP_PORT = 8765
CHAT_TIMEOUT = 35.0
READ_TIMEOUT = 15.0


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = round(p / 100 * (len(ordered) - 1))
    return ordered[idx]


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def read_process(pid: int) -> tuple[float, int] | None:
    cmd = f'$p=Get-Process -Id {pid} -ErrorAction Stop; "$($p.WorkingSet64)|$($p.Handles)"'
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or "|" not in proc.stdout:
        return None
    try:
        rss, handles = proc.stdout.strip().split("|", 1)
        return int(rss) / 1024 / 1024, int(handles)
    except ValueError:
        return None


def classify_chat(response: httpx.Response) -> str:
    if response.status_code == 429:
        return "upstream_429"
    if response.status_code != 200:
        return "error"
    try:
        meta = response.json().get("meta") or {}
    except ValueError:
        return "error"
    return "degraded" if meta.get("type") == "error" else "ok"


def classify_read(response: httpx.Response) -> str:
    if response.status_code == 429:
        return "upstream_429"
    return "ok" if response.status_code == 200 else "error"


async def login(client: httpx.AsyncClient, password: str) -> None:
    response = await client.post("/api/login", json={"code": password}, timeout=READ_TIMEOUT)
    response.raise_for_status()


async def new_session(client: httpx.AsyncClient) -> str:
    response = await client.post("/api/sessions", timeout=READ_TIMEOUT)
    response.raise_for_status()
    return response.json()["id"]


async def request_once(
    client: httpx.AsyncClient,
    session_id: str,
    scenario: str,
    seq: int,
    started: float,
) -> dict:
    begin = time.perf_counter()
    status = 0
    outcome = "error"
    error = ""
    try:
        if scenario == "kb":
            response = await client.post(
                "/api/chat",
                json={"session_id": session_id, "message": random.choice(KB_QUESTIONS)},
                timeout=CHAT_TIMEOUT,
            )
            status = response.status_code
            outcome = classify_chat(response)
        elif scenario == "tool":
            response = await client.post(
                "/api/chat",
                json={"session_id": session_id, "message": random.choice(TOOL_QUESTIONS)},
                timeout=CHAT_TIMEOUT,
            )
            status = response.status_code
            outcome = classify_chat(response)
        elif scenario == "complaint":
            response = await client.post(
                "/api/chat",
                json={"session_id": session_id, "message": f"道闸坏了车出不去，第 {seq} 次"},
                timeout=CHAT_TIMEOUT,
            )
            status = response.status_code
            outcome = classify_chat(response)
        else:
            response = await client.get(random.choice(LIST_PATHS), timeout=READ_TIMEOUT)
            status = response.status_code
            outcome = classify_read(response)
    except httpx.TimeoutException:
        error = "timeout"
    except httpx.HTTPError as exc:
        error = type(exc).__name__
    latency = (time.perf_counter() - begin) * 1000
    return {
        "scenario": scenario,
        "status": status,
        "outcome": outcome,
        "ms": round(latency, 1),
        "t": round(begin - started, 3),
        "t_end": round(time.perf_counter() - started, 3),
        "error": error,
    }


async def worker(
    client: httpx.AsyncClient,
    session_id: str,
    deadline: float,
    started: float,
    records: list[dict],
) -> None:
    while time.perf_counter() < deadline:
        scenario = random.choices(
            [name for name, _ in SCENARIO_WEIGHTS],
            weights=[weight for _, weight in SCENARIO_WEIGHTS],
        )[0]
        records.append(await request_once(client, session_id, scenario, len(records), started))
        await asyncio.sleep(random.uniform(0, 0.2))


async def sample_memory(pid: int, started: float, stop: asyncio.Event, samples: list[dict]) -> None:
    while not stop.is_set():
        sample = await asyncio.to_thread(read_process, pid)
        if sample:
            samples.append(
                {
                    "t": round(time.perf_counter() - started, 1),
                    "mb": round(sample[0], 1),
                    "handles": sample[1],
                }
            )
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            continue


async def inject_mcp(
    pid: int,
    at: float,
    duration: float,
    started: float,
    info: dict,
) -> None:
    await asyncio.sleep(at)
    info["stopped_at"] = round(time.perf_counter() - started, 1)
    await asyncio.to_thread(
        subprocess.run,
        ["taskkill", "/PID", str(pid), "/F"],
        capture_output=True,
        text=True,
        check=False,
    )
    for _ in range(25):
        if not port_open(MCP_PORT):
            break
        await asyncio.sleep(0.2)
    await asyncio.sleep(duration)
    proc = await asyncio.to_thread(
        subprocess.Popen,
        [sys.executable, str(ROOT / "scripts" / "run_mcp.py")],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    info["restart_pid"] = proc.pid
    ok = False
    for _ in range(75):
        if port_open(MCP_PORT):
            ok = True
            break
        await asyncio.sleep(0.2)
    info["restart_ok"] = ok
    info["restarted_at"] = round(time.perf_counter() - started, 1)


def window_rows(records: list[dict], scenario: str, low: float, high: float) -> list[dict]:
    return [
        r
        for r in records
        if r["scenario"] == scenario and low <= r.get("t_end", r["t"]) < high
    ]


def window_rate(records: list[dict], scenario: str, low: float, high: float) -> float | None:
    rows = window_rows(records, scenario, low, high)
    if not rows:
        return None
    return round(sum(1 for r in rows if r["outcome"] == "ok") / len(rows), 3)


def window_p95(records: list[dict], scenario: str, low: float, high: float) -> float | None:
    rows = [r for r in window_rows(records, scenario, low, high) if r["outcome"] == "ok"]
    if not rows:
        return None
    return round(percentile([r["ms"] for r in rows], 95), 1)


def summarize(
    records: list[dict],
    elapsed: float,
    samples: list[dict],
    injection: dict,
) -> dict:
    outcomes = Counter(r["outcome"] for r in records)
    total = len(records)
    ok_latencies = [r["ms"] for r in records if r["outcome"] == "ok"]
    errors = outcomes["error"]
    by_scenario = {}
    for name, _ in SCENARIO_WEIGHTS:
        rows = [r for r in records if r["scenario"] == name]
        latencies = [r["ms"] for r in rows if r["outcome"] == "ok"]
        by_scenario[name] = {
            "requests": len(rows),
            "ok": sum(1 for r in rows if r["outcome"] == "ok"),
            "degraded": sum(1 for r in rows if r["outcome"] == "degraded"),
            "errors": sum(1 for r in rows if r["outcome"] == "error"),
            "p95_ms": round(percentile(latencies, 95), 1),
        }

    memory = {}
    if samples:
        deltas = samples[-1]["mb"] - samples[0]["mb"]
        memory = {
            "start_mb": samples[0]["mb"],
            "end_mb": samples[-1]["mb"],
            "peak_mb": max(s["mb"] for s in samples),
            "delta_mb": round(deltas, 1),
            "handles_start": samples[0]["handles"],
            "handles_end": samples[-1]["handles"],
            "samples": len(samples),
        }

    recovery = {}
    if injection.get("stopped_at") is not None:
        stopped = injection["stopped_at"]
        restarted = injection.get("restarted_at", stopped)
        recovery = {
            "before_tool_success": window_rate(records, "tool", 0, stopped),
            "before_tool_requests": len(window_rows(records, "tool", 0, stopped)),
            "before_tool_p95_ms": window_p95(records, "tool", 0, stopped),
            "during_tool_success": window_rate(records, "tool", stopped, restarted),
            "during_tool_requests": len(window_rows(records, "tool", stopped, restarted)),
            "during_tool_p95_ms": window_p95(records, "tool", stopped, restarted),
            "after_tool_success": window_rate(records, "tool", restarted, elapsed + 0.01),
            "after_tool_requests": len(window_rows(records, "tool", restarted, elapsed + 0.01)),
            "after_tool_p95_ms": window_p95(records, "tool", restarted, elapsed + 0.01),
        }

    p95 = round(percentile(ok_latencies, 95), 1)
    error_rate = round(errors / total, 4) if total else 1.0
    before = recovery.get("before_tool_success")
    after = recovery.get("after_tool_success")
    recovery_ok = None
    if before and after is not None:
        recovery_ok = after >= 0.9 * before

    return {
        "total_requests": total,
        "elapsed_s": round(elapsed, 2),
        "rps": round(total / elapsed, 2) if elapsed else 0,
        "outcomes": {
            "ok": outcomes["ok"],
            "degraded": outcomes["degraded"],
            "error": errors,
            "upstream_429": outcomes["upstream_429"],
        },
        "error_rate": error_rate,
        "status_codes": dict(Counter(str(r["status"]) for r in records)),
        "latency_ms": {
            "p50": round(percentile(ok_latencies, 50), 1),
            "p90": round(percentile(ok_latencies, 90), 1),
            "p95": p95,
            "p99": round(percentile(ok_latencies, 99), 1),
            "max": round(max(ok_latencies), 1) if ok_latencies else 0.0,
        },
        "by_scenario": by_scenario,
        "memory": memory,
        "injection": injection,
        "recovery": recovery,
        "verdict": {
            "p95_under_20s": p95 < 20000 if ok_latencies else False,
            "error_rate_under_1pct": error_rate < 0.01,
            "memory_delta_under_50mb": (memory.get("delta_mb", 0) < 50) if memory else None,
            "recovery_after_injection": recovery_ok,
            "tool_p95_before_under_3s": (
                recovery["before_tool_p95_ms"] < 3000
                if recovery.get("before_tool_p95_ms") is not None
                else None
            ),
        },
    }


async def run(args: argparse.Namespace) -> dict:
    records: list[dict] = []
    samples: list[dict] = []
    injection: dict = {}
    timeouts = httpx.Timeout(CHAT_TIMEOUT, connect=5.0, read=CHAT_TIMEOUT, write=10.0, pool=5.0)

    async with httpx.AsyncClient(base_url=args.base_url, timeout=timeouts) as client:
        await login(client, args.password)
        warm_session = await new_session(client)
        for scenario, _ in SCENARIO_WEIGHTS:
            await request_once(client, warm_session, scenario, 0, time.perf_counter())
        sessions = await asyncio.gather(*(new_session(client) for _ in range(args.concurrency)))

        started = time.perf_counter()
        stop = asyncio.Event()
        sampler = asyncio.create_task(sample_memory(args.pid, started, stop, samples)) if args.pid else None
        injector = None
        if args.mcp_pid and not args.no_inject:
            injector = asyncio.create_task(
                inject_mcp(args.mcp_pid, args.inject_at, args.inject_duration, started, injection)
            )

        deadline = started + args.duration
        await asyncio.gather(
            *(worker(client, session_id, deadline, started, records) for session_id in sessions)
        )
        elapsed = time.perf_counter() - started
        if injector is not None:
            await injector
        if sampler is not None:
            stop.set()
            await sampler

    return summarize(records, elapsed, samples, injection)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="20 并发混合压测（A7）")
    parser.add_argument("--base-url", default="http://127.0.0.1:8001")
    parser.add_argument("--password", default=os.getenv("PARKING_ACCESS_CODE", "demo2026"))
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--duration", type=float, default=60)
    parser.add_argument("--pid", type=int, default=0, help="被压测 uvicorn 进程 PID，用于内存采样")
    parser.add_argument("--mcp-pid", type=int, default=0, help="MCP 进程 PID，用于失败注入")
    parser.add_argument("--inject-at", type=float, default=30)
    parser.add_argument("--inject-duration", type=float, default=15)
    parser.add_argument("--no-inject", action="store_true")
    parser.add_argument("--json", default="", help="结果写入的 JSON 路径")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    started = time.perf_counter()
    summary = asyncio.run(run(args))
    summary["config"] = {
        "base_url": args.base_url,
        "concurrency": args.concurrency,
        "duration_s": args.duration,
        "scenario_weights": dict(SCENARIO_WEIGHTS),
        "injection": not args.no_inject and bool(args.mcp_pid),
    }
    summary["wall_clock_s"] = round(time.perf_counter() - started, 1)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
