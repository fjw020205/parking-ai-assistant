"""智慧停车助手 MCP 服务器（parking-assistant）。

依赖：pip install fastmcp
运行：python parking_assistant.py
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime

from fastmcp import FastMCP

# 创建 MCP 服务器实例，名字叫 parking-assistant
mcp = FastMCP("parking-assistant")

# 模拟停车场数据：名称、位置、总车位、空余车位、每小时单价、距离（公里）
PARKING_LOTS: list[dict] = [
    {"name": "中央广场停车场", "location": "中央广场", "total": 200, "available": 48,
     "hourly_rate": 8.0, "distance_km": 0.3},
    {"name": "市民中心地下停车场", "location": "市民中心", "total": 320, "available": 12,
     "hourly_rate": 6.0, "distance_km": 0.8},
    {"name": "万象城停车场", "location": "万象城", "total": 500, "available": 0,
     "hourly_rate": 10.0, "distance_km": 1.2},
    {"name": "滨江公园停车场", "location": "滨江公园", "total": 150, "available": 76,
     "hourly_rate": 5.0, "distance_km": 2.5},
]

# 预约记录与待支付订单（内存模拟，进程重启后清空）
RESERVATIONS: list[dict] = []
ORDERS: dict[str, dict] = {}


@mcp.tool()
def find_parking(location: str, radius: float) -> list[dict]:
    """查询指定位置附近有空余车位的停车场。

    参数：
        location: 目标位置，如"中央广场"，按名称做包含匹配。
        radius: 搜索半径，单位公里，只返回距离不超过该值的停车场。

    返回：
        停车场列表，每项包含名称、位置、空余车位数、每小时单价和距离（公里）；
        没有匹配结果时返回空列表。
    """
    results = []
    for lot in PARKING_LOTS:
        # 位置匹配且距离在半径内，并且确实还有空位
        if location in lot["location"] and lot["distance_km"] <= radius and lot["available"] > 0:
            results.append({
                "name": lot["name"],
                "location": lot["location"],
                "available": lot["available"],
                "hourly_rate": lot["hourly_rate"],
                "distance_km": lot["distance_km"],
            })
    # 由近到远排序，方便用户挑最近的
    return sorted(results, key=lambda item: item["distance_km"])


@mcp.tool()
def calculate_fee(entry_time: str, exit_time: str, hourly_rate: float) -> dict:
    """根据进场时间、出场时间和每小时单价计算停车费。

    参数：
        entry_time: 进场时间，格式"YYYY-MM-DD HH:MM"。
        exit_time: 出场时间，格式"YYYY-MM-DD HH:MM"。
        hourly_rate: 每小时单价，单位元，必须大于 0。

    返回：
        包含订单号 order_id、时长（分钟）、计费小时数、单价和应付金额 total_fee；
        不足一小时按一小时计。时间格式错误或出场早于进场时抛出 ValueError。
    """
    fmt = "%Y-%m-%d %H:%M"
    try:
        entry = datetime.strptime(entry_time, fmt)
        exit_ = datetime.strptime(exit_time, fmt)
    except ValueError as exc:
        raise ValueError("时间格式应为 YYYY-MM-DD HH:MM") from exc

    if exit_ <= entry:
        raise ValueError("出场时间必须晚于进场时间")
    if hourly_rate <= 0:
        raise ValueError("每小时单价必须大于 0")

    minutes = int((exit_ - entry).total_seconds() // 60)
    hours = math.ceil(minutes / 60)  # 不足一小时按一小时计
    total_fee = round(hours * hourly_rate, 2)

    # 生成待支付订单，供 pay_fee 使用
    order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    ORDERS[order_id] = {"order_id": order_id, "total_fee": total_fee, "status": "unpaid"}

    return {
        "order_id": order_id,
        "entry_time": entry_time,
        "exit_time": exit_time,
        "duration_minutes": minutes,
        "billed_hours": hours,
        "hourly_rate": hourly_rate,
        "total_fee": total_fee,
    }


@mcp.tool()
def reserve_spot(lot_name: str, time: str) -> dict:
    """预约指定停车场的一个车位。

    参数：
        lot_name: 停车场名称，需与查询结果中的名称一致。
        time: 预约时间，格式"YYYY-MM-DD HH:MM"。

    返回：
        包含预约号 reservation_id、停车场、预约时间、状态和剩余空位；
        停车场不存在、没有空位或时间格式错误时抛出 ValueError。
    """
    try:
        datetime.strptime(time, "%Y-%m-%d %H:%M")
    except ValueError as exc:
        raise ValueError("时间格式应为 YYYY-MM-DD HH:MM") from exc

    lot = next((item for item in PARKING_LOTS if item["name"] == lot_name), None)
    if lot is None:
        raise ValueError(f"未找到停车场：{lot_name}")
    if lot["available"] <= 0:
        raise ValueError(f"{lot_name} 已无空余车位")

    lot["available"] -= 1  # 预约成功占用一个车位
    reservation = {
        "reservation_id": f"RSV-{uuid.uuid4().hex[:8].upper()}",
        "lot_name": lot_name,
        "time": time,
        "status": "reserved",
        "remaining_available": lot["available"],
    }
    RESERVATIONS.append(reservation)
    return reservation


@mcp.tool()
def locate_car(lot_name: str, floor: int, spot_number: str) -> dict:
    """反向寻车：根据停车场、楼层和车位号返回车位位置描述。

    参数：
        lot_name: 停车场名称。
        floor: 车位所在楼层，负数表示地下层，如 -2 表示地下二层。
        spot_number: 车位号，如"B-208"。

    返回：
        包含停车场、楼层、车位号和位置描述 description；
        停车场不存在或车位号为空时抛出 ValueError。
    """
    if not spot_number.strip():
        raise ValueError("车位号不能为空")
    lot = next((item for item in PARKING_LOTS if item["name"] == lot_name), None)
    if lot is None:
        raise ValueError(f"未找到停车场：{lot_name}")

    floor_text = f"地下{abs(floor)}层" if floor < 0 else f"{floor}层"
    # 车位号首字母视为分区，如 B-208 位于 B 区
    zone = spot_number.strip()[0].upper()
    description = f"{lot_name} {floor_text} {zone}区 {spot_number}号车位"

    return {
        "lot_name": lot_name,
        "floor": floor,
        "spot_number": spot_number,
        "zone": zone,
        "description": description,
    }


@mcp.tool()
def pay_fee(order_id: str, amount: float) -> dict:
    """模拟停车缴费。

    参数：
        order_id: calculate_fee 返回的订单号。
        amount: 支付金额，单位元，不能少于订单应付金额。

    返回：
        包含订单号、支付金额、支付状态和交易流水号；
        订单不存在、重复支付或金额不足时抛出 ValueError。
    """
    order = ORDERS.get(order_id)
    if order is None:
        raise ValueError(f"订单不存在：{order_id}")
    if order["status"] == "paid":
        raise ValueError(f"订单已支付，请勿重复提交：{order_id}")
    if amount < order["total_fee"]:
        raise ValueError(f"支付金额不足，应付 {order['total_fee']} 元")

    order["status"] = "paid"
    return {
        "order_id": order_id,
        "amount": round(amount, 2),
        "status": "paid",
        "transaction_id": f"TXN-{uuid.uuid4().hex[:10].upper()}",
        "message": "支付成功",
    }


@mcp.tool()
def get_available_spots(lot_name: str) -> dict:
    """查询指定停车场实时空余车位（一期为模拟数据）。

    参数：
        lot_name: 停车场名称，可传全名或名称片段，如"中央广场"。

    返回：
        停车场名称、总车位、空余车位、数据时间和模拟数据标记；
        未找到停车场时抛出 ValueError。
    """
    name = (lot_name or "").strip()
    lot = next((item for item in PARKING_LOTS if item["name"] == name), None)
    if lot is None:
        lot = next((item for item in PARKING_LOTS if name and name in item["name"]), None)
    if lot is None:
        raise ValueError(f"未找到停车场：{lot_name}")

    return {
        "lot_name": lot["name"],
        "total": lot["total"],
        "available": lot["available"],
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "simulated": True,
    }


@mcp.tool()
def get_daily_revenue(date: str = "") -> dict:
    """调取指定日期的停车营收简报（一期为模拟数据）。

    参数：
        date: 日期，格式"YYYY-MM-DD"，留空表示今天。

    返回：
        日期、总营收、订单数、环比变化、数据时间和模拟数据标记。
    """
    day = (date or "").strip() or datetime.now().strftime("%Y-%m-%d")
    try:
        datetime.strptime(day, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("日期格式应为 YYYY-MM-DD") from exc

    return {
        "date": day,
        "total_revenue": 18640.50,
        "orders": 923,
        "change_pct": 6.2,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "simulated": True,
    }


if __name__ == "__main__":
    mcp.run()
