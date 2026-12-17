# VoyageMind（智途） · Windows 本地开发

双击 start-local.cmd，打开 http://127.0.0.1:8517/ 。按 Ctrl+C 停止网页服务。第一次搜索会在内存中构建索引，重启后需重建。

- 输入 `/搜索 杭州看水鸟` 只在本机查询，搜索记录不会拼入后续模型对话。
- 普通对话和路线规划需要在项目根目录 .env 的 DEEPSEEK_API_KEY= 后填写自己的密钥，保存后重启。请勿分享 .env。在线模型会收到提问、相关上下文和召回的景点资料，按服务商规则计费。RAGAS 评测也会调用在线模型。
- 默认以 deepseek-flash 识别意图和生成回答。Ollama 的 qwen3-embedding:0.6b 只生成向量，服务地址为 127.0.0.1:11434。保持 SMARTVOYAGE_COMPACT=0。
- start-local.cmd 通过 run_local.py 启动网页和三个 A2A 专家（5005 至 5007）。未配置 MYSQL_PASSWORD 时，按需从 Open-Meteo 及携程获取天气和列车数据，进程内缓存 15 分钟。列车仅提供参考时刻和起价，模拟预订不会出票或扣款。若使用 MySQL，请先按 README 创建数据库和采集快照，再配置 MYSQL_PASSWORD 并重启。

## 重新搭建

使用 Python 3.12 和 uv。在本目录运行以下 PowerShell 命令，已配置的环境无需重复执行。

```powershell
uv venv --python 3.12
uv pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
ollama pull qwen3-embedding:0.6b
.\.venv\Scripts\python.exe -X utf8 -m unittest test.test_rag test.test_hybrid test.test_live_feed test.test_memory
.\start-local.cmd
```

## 旅行记忆与流式对话

双击 start-local.cmd 后，进入网页右上角的“旅行偏好”。可填写预算、交通、兴趣和其他要求，也可以发送 `/记住 带长辈出行，尽量少走路`。只有主动保存的偏好会跨对话保留。清空对话保留偏好，删除全部记忆同时清空两者。旧版服务进程内的历史不会迁移。

默认使用 data/memory.sqlite3，按浏览器签名 Cookie 区分。保留最近 30 轮对话，普通问答取最近 3 轮作为上下文，不含 /搜索 和 /记住。对话和偏好以明文保存在本机，请勿输入敏感信息。Cookie 有效期 90 天，清除 Cookie 或更换 SMARTVOYAGE_SECRET 后无法从原浏览器找回记录，但磁盘记录不会自动删除。请先在网页删除全部记忆。重新搭建时在 .env 配置稳定、随机的 SMARTVOYAGE_SECRET，避免重启后会话失效。

FastAPI 接口文档位于 http://127.0.0.1:8517/docs 。网页使用 POST /api/chat/stream 读取 SSE。普通 JSON 客户端仍可调用 POST /api/chat。复合问题的独立查询并发执行，第一项支持逐段输出，其余按提问顺序返回。模拟订单不放入并发队列。

### 可选 MySQL 存储

先准备好独立数据库和项目用户。设置以下变量并重启，程序会创建 voyage_memory 表。若需要通过本机直连数据源获取天气与列车信息，保留 SMARTVOYAGE_FEED=live。切换存储不会迁移已有数据。

```ini
SMARTVOYAGE_MEMORY=mysql
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_DATABASE=travel_rag
MYSQL_USER=项目数据库用户
MYSQL_PASSWORD=项目数据库密码
SMARTVOYAGE_FEED=live
```

如需恢复本机存储，将 SMARTVOYAGE_MEMORY 改为 sqlite 后重启。


## 第三阶段 · 追问、工作流与检索

网页普通问答使用 workflow.py 的 LangGraph 工作流。模型拆分意图后，程序按城市和上下文检查追问，缺少指代时进入澄清分支，其他问题交给 coordinator.py 分发。独立查询可以同时执行，模拟订单按序执行。指定景点路线、/搜索 和 /记住 保留各自入口。

试问“厦门哪里可以看海防炮台？”，再问“那里明天会下雨吗？”。天气数据以城市为单位。

SMARTVOYAGE_RANKING 可选 bm25、dense、rrf、weighted 和 rerank，默认 rerank。默认方案合并两路召回，按每个父文档的最高段落向量相似度排序，同分保留 RRF 顺序。它复用本机嵌入向量，没有另装交叉编码器。明确指定两个以上景点的请求优先保留指定景点。

只缓存检索结果编号，不缓存整段对话或在线回答。本地内存最多保留 512 项，15 分钟过期。默认访问 127.0.0.1:6379，连接失败后 30 秒内只用本机内存。可通过 SMARTVOYAGE_REDIS_URL 指定服务。已有 Docker 环境可在项目根目录执行下面的命令启动独立 Redis。

```powershell
docker compose -f deploy/redis.compose.yml up -d
```

### 复现实验

```powershell
uv pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -X utf8 -m unittest test.test_rag test.test_hybrid test.test_live_feed test.test_memory test.test_workflow
.\.venv\Scripts\python.exe -X utf8 -m evaluation.ablation
```

报告保存在 evaluation/ablation_results.json 和 evaluation/extra_results.json。每个问题按标注景点全名判断，比较检索器本身，排除改写、手动点名优先和生成过程。原有 30 题用于开发，另拟 12 题用于补充验证。下表是第一条结果命中数。

| 方案 | 原有 30 题 | 新增 12 题 |
|---|---:|---:|
| BM25 | 25 | 6 |
| 向量 | 30 | 11 |
| RRF | 29 | 9 |
| 加权重排 | 28 | 10 |
| 语义重排 | 30 | 11 |

默认方案两组题的前两条均覆盖目标。青岛别墅街区问题的标注为八大关，实际排在第二。该结果与纯向量方案持平，小样本无法证明普遍收益。Redis 单测通过 fakeredis 模拟，真实服务器需要另行联调。

## 第四阶段 · 本机账号与多对话

启动后从左下角登录或注册，手机上先点左上角菜单。用户名为 3 至 32 位中文、英文字母、数字或下划线，英文统一转小写。密码长度为 8 至 128 个字符。访客与账号分开，登录时不合并记录，退出后返回原浏览器的访客身份。

- 每个身份最多 30 个对话，每个对话保留最近 30 轮。旅行偏好在同一身份下共享。清空只清当前对话，删除移除当前对话，旅行偏好里的删除全部记忆会清除此身份的全部对话和偏好，不会注销账号。
- 用户名、scrypt 密码哈希和可撤销登录记录保存在 data/accounts.sqlite3。JWT 使用 HttpOnly Cookie，有效期 7 天。退出会撤销当前令牌。账号库和 MySQL 中的 voyage_memory 需一起备份，切勿提交账号库、密钥或 .env 文件。
- 访客和登录账号都可以调用在线模型。此版本仅面向本机，保持 127.0.0.1 监听。请勿直接公开到互联网。
- 浏览器调用 POST /api/chat/stream 时使用 progress=true 获取实际工作流阶段。默认接口仍返回 delta 和 done。GET /api/memory 返回版本及会话摘要，网页提交时使用 X-Voyage-Version 保护旧标签页。POST /api/conversations 支持 new、switch、rename、delete。
- 运行回归测试：`.\.venv\Scripts\python.exe -X utf8 -m unittest test.test_workspace test.test_workflow test.test_memory test.test_hybrid test.test_rag test.test_live_feed`
