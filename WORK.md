# WORK.md · 智慧停车 AI 运营助手（一期）

## 一、项目是什么

面向停车运营人员与车主的 H5 智能助手：知识库问答（带出处）、空位/营收查询、投诉工单。技术栈：Python 3.12 + FastAPI + 原生 H5 + SQLite + jieba/BM25 + fastembed 本地向量 + fastmcp（HTTP）。

## 二、怎么跑、怎么测

```powershell
# 启动 MCP 工具服务（127.0.0.1:8765/mcp）
python scripts/run_mcp.py

# 启动 Web（另开终端，127.0.0.1:8000）
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 跑全部测试
python -m pytest tests -q

# 只跑单个测试
python -m pytest tests/test_chat.py::test_multi_turn_pronoun_uses_last_lot -q

# 查看数据库迁移状态（表结构变更后先 --status 再 --up）
python scripts/migrate.py --status

# 推 GitHub（本机代理不可用时用这行；schannel 握手失败也用它）
git -c http.proxy= -c https.proxy= -c http.sslBackend=openssl push

# 风格检查 / 一键自动检查
python -m ruff check app scripts tests parking_assistant.py
python scripts/check_all.py
```

## 三、这个项目要做到什么程度（定级）

**T1**（公网演示 + 共享口令，无真实账号体系）；叠加 **M**（运行时可切换真实大模型，默认 Mock）。一期不允许裁剪范围，24 条验收全部交付。

## 四、不许动的文件和目录

- `data/`：运行期数据库与备份，不提交、不手工改。
- `data/backups/`：恢复用，只通过备份任务写入。
- 不要用多个 Web 实例共用同一个 `parking.db`（SQLite 单写）。
- 不改 `parking_assistant.py` 中原有 5 个工具的行为，只在末尾追加工具。

## 五、数字（先估，跑起来再改）

- 同时使用人数：目标 20 并发以内，单实例。
- 单次请求耗时上限：模型 20 秒、MCP 工具 10 秒，超时走友好提示。
- 每月接口费用预算：一期 0（Mock 模型）；接真实模型后按 token 另算。
- 每条回复长度上限：用户输入 2000 字；知识库片段每条约 220 字。
- 知识库：≤50 份文档，单文件 ≤10MB，仅 UTF-8 的 `.md/.txt`。
- 向量模型：`BAAI/bge-small-zh-v1.5`（约 95MB，首次启动下载）；加载失败自动退回 BM25。

## 六、本项目的自动检查

| 要求 | 落地命令 |
|---|---|
| 密钥拦截 | `python scripts/check_secrets.py` |
| 检查全绿 | `python scripts/check_tests.py`（ruff + pytest） |
| 越界提示 | `python scripts/check_scope.py`（解析 spec.md 任务卡范围） |
| 一键执行 | `python scripts/check_all.py` |
| 数据库迁移 | `python scripts/migrate.py --status`；执行 `--up`（执行前自动备份，失败整批回滚），表结构变更必须新增版本 |
| 权限校验 | 所有业务接口经 `auth.authed`；`tests/test_*` 中有未登录 401 用例 |

## 七、这个项目反复踩过的坑

见 [problem.md](problem.md)：PowerShell 中文 JSON 编码、375px 视口测量方式、审计条数边界、冻结配置的测试写法、任务卡范围与文档同步。

## 八、欠债表（未做与卡点）

| 事项 | 现状 | 是否卡上线 | 计划 |
|---|---|---|---|
| 公网访问 | 已用 tunnelmole 免费 HTTPS 隧道恢复（2026-12-06，当前 `https://se8gpk-ip-117-154-243-167.tunnelmole.net`，已验证公网健康检查与手机语音）；localhost.run 免费档被限速到 60 秒/请求后断线，cloudflared 匿名隧道仍报 `invalid UUID length: 0` | 否（临时可用） | 隧道进程随会话存续、域名每次变化；正式演示前换 ngrok 静态域名或 Cloudflare 命名隧道 |
| 手机端语音 | 录音上传 + 腾讯云一句话识别已真机通过（华为 Pura 70 Pro 自带浏览器，短句端到端 4.5 秒，转写 2.1 秒）；长句约 20 秒，瓶颈在上传 | 否 | 继续优化可选：换隧道或做流式识别（二期候选） |
| 推 GitHub | 已推送公开仓库 https://github.com/fjw020205/parking-ai-assistant（main + v1.0.0 / v1.1.0 / v1.2.0 标签与 release） | 否 | 后续改动按版本打 tag 推送 |
| 数据库迁移脚本 | 已提供 `scripts/migrate.py`：按 `PRAGMA user_version` 顺序执行，`--up` 前自动备份、失败整批回滚；当前版本 1，无待执行迁移 | 否 | 每次改表结构前新增一条迁移并先备份 |
| 压测 | 已完成三轮 20 并发 × 60 秒真实模型压测：最近一轮 1343 请求、RPS 22.03、错误率 0、p95 1.90 秒、工具 p95 1.16 秒、工具成功率注入前/恢复后均 100%，详见 [压测报告](docs/压测报告.md) | 否 | 改检索、数据层或并发模型后重跑 |
| 事件循环阻塞（已修） | 真实原因是每次模型调用重建 `httpx.AsyncClient`（同步建 SSL 上下文约 650–810ms）；已改为复用客户端，另把 `PRAGMA journal_mode=WAL` 移到初始化 | 否 | 已修；复测见压测报告第五节 |
| 工具 p95 未达 3 秒（已修） | 根因是事件循环上每轮 6–8 次同步 SQLite 连接与提交；已加 `asyncio.to_thread` 异步包装并把对话链路 await 化，复测工具 p95 1.16 秒 | 否 | 已修；复测见压测报告第五节「第三轮复测」 |
| 账号权限 / 真实停车系统 / 外部工单 / 生产监控 | 一期明确不做 | 否 | 二期 |
