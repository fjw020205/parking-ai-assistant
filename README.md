# 智慧停车 AI 运营助手（一期）

面向运营人员和车主的 H5 助手：文档问答（带出处）、实时空位 / 当日营收查询、投诉工单。

## 怎么跑起来

```powershell
# 1. 安装依赖（Python 3.12）
python -m pip install -r requirements.txt

# 2. 先启动 MCP 工具服务（127.0.0.1:8765/mcp）
python scripts/run_mcp.py

# 3. 另开一个终端启动 Web（127.0.0.1:8000）
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

浏览器打开 <http://127.0.0.1:8000>，输入访问口令（默认值见 `app/config.py` 的 `access_code`，本地演示可直接使用；对外演示前必须用环境变量 `PARKING_ACCESS_CODE` 改掉）。

首次启动会加载本地向量模型 `BAAI/bge-small-zh-v1.5`（约 95MB，缓存在用户目录）；国内网络可先设置 `$env:HF_ENDPOINT="https://hf-mirror.com"`。不想下载或离线部署时设 `PARKING_EMBEDDING=off`，检索自动退回纯 BM25。

公网演示用临时 HTTPS 隧道指向 8000 端口（手机麦克风必须 HTTPS）：

```powershell
npx --yes tunnelmole 8000
```

隧道域名每次启动都会变化，正式演示前要重新测试登录与语音。

语音输入改为“录音上传 + 服务端转写”（腾讯云一句话识别），必须通过 HTTPS 或 localhost 访问才能用麦克风；未配置 `PARKING_ASR_*` 时接口返回“语音识别未配置”，文字输入不受影响。

## 怎么测

```powershell
python -m pytest tests -q                                     # 70 项单元/接口测试
python -m ruff check app scripts tests parking_assistant.py   # 风格检查
python scripts/check_all.py                                   # 密钥扫描 + 越界检查 + 风格与测试
python scripts/migrate.py --status                            # 数据库迁移状态；执行用 --up（自动先备份）
```

## 默认账号与数据在哪

- 访问口令：`app/config.py` 中的演示默认值；生产必须用环境变量 `PARKING_ACCESS_CODE` 覆盖，不要沿用默认值。
- 数据库：`data/parking.db`（SQLite，WAL 模式）。
- 备份：`data/backups/parking-时间戳.db`，最多保留 7 份。
- 知识库：首次启动写入 5 份占位文档（存数据库）；管理页 `/admin` 可上传 `.md/.txt`（≤10MB）。
- 会话、工单、审计都落同一数据库，管理页可查看工单与最近 200 条工具调用。

完整环境变量见 [部署说明](docs/部署说明.md)。

## 这个项目最容易坏在哪

1. **MCP 服务没启动或超时**：空位、营收问题会返回“停车数据服务暂时不可用”，不是崩溃；先确认 8765 端口进程。
2. **演示模式回答偏模板化**：未配置 `PARKING_LLM_PROVIDER=openai` 和密钥时使用 Mock 模型，回答质量弱于真实模型，页面会显示“演示模式”。
3. **隧道与语音**：临时隧道域名每天变化，且非 HTTPS 时浏览器不给麦克风；演示前先实测。
4. **SQLite 单写**：同时写入过多会等待；一期按 20 并发以内设计，不要多实例共用同一数据库文件。
5. **知识库检索**：占位文档换成甲方真实文档后，需要重新核对收费类问题的命中效果；向量模型加载失败会自动退回 BM25，此时口语化问法命中率会下降，日志里搜“检索退化为 BM25”可确认。
