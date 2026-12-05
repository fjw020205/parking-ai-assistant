"""最简单的 MCP 服务器示例：计算器（calculator）。

依赖：pip install fastmcp
运行：python calculator.py
"""

from fastmcp import FastMCP

# 创建 MCP 服务器实例，名字叫 calculator
mcp = FastMCP("calculator")


@mcp.tool()
def add(a: int, b: int) -> int:
    """计算两个整数的和"""
    return a + b


@mcp.tool()
def subtract(a: int, b: int) -> int:
    """计算两个整数的差"""
    return a - b


if __name__ == "__main__":
    print(add(1, 2))        # 应该打印 3
    print(subtract(5, 3))   # 应该打印 2
    # mcp.run()
