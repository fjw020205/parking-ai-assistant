# problem.md · 智慧停车 AI 运营助手

按时间倒序，最新在最上面。

## 2026-12-06 · 手机语音一直卡在「正在听，请说话」

- 编号：P-010 ｜ 类别：实现/前端 ｜ 状态：已解决（真机复测通过）
- 现象：手机浏览器点麦克风后提示「正在听，请说话…」，长时间无识别结果，也没有任何失败提示，只能刷新页面。
- 原因：`webkitSpeechRecognition` 在两种情况下不会回调 `result` 或 `error`：① 手机浏览器无法访问其语音服务（安卓 Chrome 依赖 Google 语音服务，国内网络通常不可达）；② 识别会话被系统静默结束但未触发 `onend` 的可用结果。原代码没有超时与「onend 无结果」分支，界面停在初始提示。
- 处理：`static/app.js` 增加 8 秒超时兜底（超时后 `abort()` 并提示「语音识别超时，请重试或改用文字输入」）、`network` 错误单独提示、`onend` 无结果时提示「没有识别到语音」，再次点击可停止录音；真机又出现「启动失败」，说明部分手机浏览器 `start()` 会直接抛错（对象存在但服务不可用），已补 `InvalidStateError` 分支并提示「语音服务未响应」，错误名只写控制台。
- 最终方案：华为 Pura 70 Pro 自带浏览器无 Web Speech 服务，改为前端录音（WebAudio 采集、转 16k 单声道 WAV）上传 `/api/asr`，服务端调腾讯云一句话识别（`app/asr.py`，手写 TC3 签名），密钥只存用户环境变量；前端保留 30 秒自动结束、静音与超长拦截。
- 预防：① 加进测试用例 —— 语音链路覆盖「未登录、未配置、坏数据、空录音、超长、成功、上游失败」七个分支；② 写进规则 —— 依赖外部服务的交互必须带超时，不允许无限等待。
- 复测：2026-12-06 华为 Pura 70 Pro 自带浏览器经 HTTPS 隧道通过，短句端到端 4.5 秒（转写 2.1 秒），长句约 20 秒（瓶颈在手机上行与隧道中转）。
- 版本节点：v1.2.0

## 2026-12-05 · git push 连接 GitHub 失败（本地代理未启动 + schannel 握手不稳）

- 编号：P-009 ｜ 类别：环境 ｜ 状态：已解决
- 现象：`gh repo create` 建库成功，但随后 `git push` 报 `Failed to connect to github.com:443 over proxy 127.0.0.1 after 1 ms`；去掉代理后又间歇报 `schannel: failed to receive handshake` 与 `Recv failure: Connection was reset`，其中一次直接挂住直到超时。
- 原因：全局 git 代理指向未启动的 `127.0.0.1:7890`；直连时 Windows schannel 的 TLS 握手不稳定。
- 处理：推送时临时覆盖配置并改用 OpenSSL 后端：`git -c http.proxy= -c https.proxy= -c http.sslBackend=openssl push`，一次成功。
- 预防：① 写进规则——推 GitHub 前先确认代理端口在监听，schannel 报错就换 OpenSSL 后端；② 写进 WORK.md 的常用命令。
- 版本节点：27245a5

## 2026-12-05 · 20 并发下工具请求超时降级（事件循环被同步 SSL 上下文阻塞）

- 编号：P-007 ｜ 类别：实现/性能 ｜ 状态：已解决
- 现象：20 并发混合压测 p95 11.8 秒达标，但工具请求 p95 9.2 秒，注入前成功率仅 66.7%，部分请求在 MCP 正常时已触发 10 秒超时并降级；低并发冒烟时工具请求仅 82 毫秒。
- 原因：**初判错误**——先怀疑 `TextEmbedding.embed` 同步执行阻塞事件循环，把它移入线程池后复测毫无改善（工具成功率仍 66.7%）。用 `py-spy dump` 抓主线程栈才发现真正原因：`OpenAIProvider.answer` 每次请求都新建 `httpx.AsyncClient`，构造时同步执行 `ssl.create_default_context`，单次阻塞 650–810 ms；8 个并发知识库请求串行叠加，工具请求被拖到 MCP 10 秒超时。另发现 `PRAGMA journal_mode=WAL` 在每次连接时重复执行，并发下争抢排他锁。
- 处理：`app/llm.py` 改为模块级复用同一个 `httpx.AsyncClient`；`app/db.py` 把 WAL 设置移到 `init_db()` 执行一次；检索/重建的线程池化保留。复测：744 请求、RPS 12.14、p95 3.45 秒、错误率 0，工具成功率注入前/恢复后均 100%。
- 预防：① 加进测试用例 —— `test_openai_provider_reuses_http_client` 断言客户端只创建一次；② 加进压测用例 —— 每次改模型调用或并发模型后重跑 `scripts/load_test.py` 对比；③ 写进规则 —— 性能问题先抓栈再改代码，不靠猜测。
- 版本节点：v1.1.0 之后（未发版），见 `docs/压测报告.md` 第五节

## 2026-12-05 · 修复后工具 p95 仍高于 3 秒

- 编号：P-008 ｜ 类别：实现/性能 ｜ 状态：已解决
- 现象：P-007 修复后工具成功率达到 100%，但注入前工具 p95 仍为 5.16 秒，高于 3 秒目标。
- 原因：`py-spy` 显示主线程大量时间停在 `app/db.py` 的 `connect/commit/close`；每个对话请求约 6–8 次「新开连接 + 提交」同步执行在事件循环上，20 并发时拖慢 MCP 调用的调度。
- 处理：`app/db.py` 增加 `aexecute/aexecutemany/aquery_all/aquery_one`（`asyncio.to_thread` 包装），`app/orchestrator.py`、`app/chat_api.py` 的 async 链路全部 await 化，`app/audit.py` 增加 `arecord`、`app/tickets.py` 增加 `acreate_ticket`。复测：1343 请求、RPS 22.03、错误率 0、p95 1.90 秒，注入前工具 p95 1.16 秒（目标 ≤3 秒），工具成功率注入前/恢复后均 100%。
- 预防：① 加进测试用例 —— `tests/test_db.py` 用慢连接证明等待期间事件循环仍在推进；② 加进压测用例 —— 改数据层后必须重跑 `scripts/load_test.py`，对比 `before_tool_p95_ms`；③ 写进规则 —— async 函数内禁止直接调用同步 `db.execute/query_*`。
- 版本节点：v1.1.0 之后（未发版），见 `docs/压测报告.md` 第五节「第三轮复测」

## 2026-12-05 · 口语化问法检索不到知识库

- 编号：P-006 ｜ 类别：实现/检索 ｜ 状态：已解决
- 现象：评测集中“道闸抬不了杆怎么办”检索为空并走兜底；文档里其实有“道闸无法抬杆”。线上同类问法（如“退钱要等几天”）也依赖字面重合才能命中。
- 原因：BM25 只认字面词。问句分词后仅命中“道闸”一个词，得分低于置信阈值；文档用“无法抬杆”、用户说“抬不了杆”，没有共同词。
- 处理：引入 fastembed + `BAAI/bge-small-zh-v1.5` 本地向量检索，与 BM25 用 RRF 融合；向量相似度阈值 0.5（实测相关问法 0.63–0.84，无关问法 0.26–0.43）；模型不可用时自动退回 BM25。
- 预防：加进测试用例 —— `test_vector_recall_for_colloquial_query` 与 `test_vector_below_threshold_returns_empty`；加进 `scripts/eval_llm.py` 20 条问题集，换模型或换真实文档后必须重跑。
- 版本节点：v1.1.0

## 2026-12-05 · 任务卡允许文件与实际交付不一致

- 编号：P-005 ｜ 类别：需求/文档 ｜ 状态：已解决
- 现象：spec.md 卡 7 只列了 `app/backup.py`、`scripts/`、文档等，实际还新增了 `app/lots.py`、`app/__init__.py`、`tests/conftest.py`、`tests/test_backup.py`、依赖清单与 `ruff.toml`，越界检查无法通过。
- 原因：任务卡是开工前写的，拆卡时没有把测试夹具与依赖清单算进范围。
- 处理：补齐卡 7 的允许改动清单，并让 `scripts/check_scope.py` 直接解析 spec.md，范围与文档保持同一份来源。
- 预防：加进自动检查 —— `check_all.py` 每次执行越界检查，文档与实际不一致会直接失败。
- 版本节点：v1.0.0

## 2026-12-05 · 模型超时用例因冻结配置报错

- 编号：P-004 ｜ 类别：实现/测试 ｜ 状态：已解决
- 现象：`test_model_timeout_returns_friendly_message` 抛 `FrozenInstanceError: cannot assign to field 'llm_timeout'`。
- 原因：`Settings` 是 `frozen=True` 的 dataclass，测试直接 monkeypatch 字段不合法；且原写法把 `answer_with_timeout` 整个替换掉，没有覆盖真实超时分支。
- 处理：改为 monkeypatch `llm.get_provider` 返回慢 Provider，并替换模块级 `llm.settings` 为只含 `llm_timeout` 的简单对象，让 `asyncio.wait_for` 真实触发。
- 预防：加进测试用例 —— 超时、工具失败两条降级路径都有独立用例，且断言回复等于固定友好文案。
- 版本节点：v1.0.0

## 2026-12-05 · 375px 视口无法用浏览器自动化设置

- 编号：P-003 ｜ 类别：验证/工具 ｜ 状态：已解决
- 现象：浏览器自动化工具不支持设置 375×812 视口，移动端验收缺少运行时数据。
- 原因：工具能力限制（仅窗口级截图，不能改视口尺寸）。
- 处理：写同源 iframe 探针页面加载对话页，读取 `scrollWidth`、输入框与发送按钮右边界、免责声明底边；测量后删除探针。
- 预防：加进验证记录 —— 移动端结论必须附运行时测量值，不能只写“看起来正常”；探针类临时文件用完即删。
- 版本节点：v1.0.0

## 2026-12-05 · 审计条数参数返回 422

- 编号：P-002 ｜ 类别：实现 ｜ 状态：已解决
- 现象：`/api/audit?limit=9999` 返回 422，用例期望 200 并自动截断到 500。
- 原因：`Query(le=500)` 把上限做成硬校验，与“超额自动截断”的约定冲突。
- 处理：改为 `Query(200, ge=1)`，由 `recent()` 内部统一截断到 500。
- 预防：加进测试用例 —— 保留 `limit=9999` 与 `limit=0` 两个边界断言。
- 版本节点：v1.0.0

## 2026-12-05 · PowerShell 发送中文 JSON 出现乱码

- 编号：P-001 ｜ 类别：环境/验证 ｜ 状态：已解决
- 现象：用 `Invoke-RestMethod` 联调时，服务端收到乱码，所有问题都走兜底。
- 原因：PowerShell 5 默认按本地编码发送 JSON，未声明 UTF-8。
- 处理：改用 `[System.Text.Encoding]::UTF8.GetBytes(...)` 并显式指定 `application/json; charset=utf-8`；端到端验证改用 Python httpx 脚本。
- 预防：写进规则（部署说明与验证记录注明“联调用 UTF-8 客户端”）；端到端验证统一用 Python 脚本，不再用 PowerShell 发中文 JSON。
- 版本节点：v1.0.0
