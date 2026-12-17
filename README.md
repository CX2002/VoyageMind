# VoyageMind（智途）

基于 LangGraph 与混合检索的多智能体旅行规划系统。可以结合个人偏好规划路线，查询天气和列车参考时刻，在多个对话之间切换。预订仅供演示。

## 在 Windows 上启动

在项目根目录双击 `start-local.cmd`，打开 [VoyageMind（智途）](http://127.0.0.1:8517/)。已配置的环境无需重新建库。首次安装、模型配置与测试步骤见 [Windows 开发说明](docs/windows-deepseek.md)。

- 在线问答使用 DeepSeek，本地 Ollama 负责生成向量。输入 `/搜索 杭州看水鸟` 可以只查本地资料。
- 点击侧栏的“新对话”保留之前的记录。登录账号和访客分别保存历史与偏好。
- [接口文档](http://127.0.0.1:8517/docs)提供对话、偏好、账号和路线等接口。
- [检索对比](evaluation/ablation_results.json)与[补充评测](evaluation/extra_results.json)记录了本项目的实测结果。

![VoyageMind（智途）首页](docs/screenshots/voyagemind-home.png)

## 来源与兼容性

项目基于 [sun-mine 的 SmartVoyage](https://github.com/sun-mine/-MultiAgent-SmartVoyage) 二次开发，参考了 [Arlood 的 SmartVoyage](https://github.com/Arlood/SmartVoyage) 的记忆和服务设计。上游截图保留在 docs/screenshots 中。

为沿用原有部署，保留 `SMARTVOYAGE_*` 环境变量、`smartvoyage_local` 数据库、Redis 缓存键以及现有 Docker Compose 项目标识。无需修改密钥或迁移账号。

## 部署与采集

以下内容保留上游的 Linux 部署示例、模型选项及历史评测数据。当前 Windows 环境请使用上方的本地启动说明。

线上目录为 `/caoshutong/project2`，Caddy 将 `/project2/*` 转发到本机 8517 端口。部署时先安装依赖并创建 MySQL 数据库 `travel_rag`。在根目录创建仅服务用户可读写的 `.env`（权限 600），根据下方模型配置填写 `CUSTOM_BASE_URL`、`CUSTOM_API_KEY`、`CUSTOM_MODEL=qwen3.7-flash` 和 `CUSTOM_AUTH_MODE=bearer`，另填以下设置。

```dotenv
SMARTVOYAGE_COMPACT=1
MYSQL_HOST=localhost
MYSQL_USER=你的数据库用户
MYSQL_PASSWORD=你的数据库密码
MYSQL_DATABASE=travel_rag
QWEATHER_HOST=控制台专属域名
QWEATHER_KEY=和风天气密钥
VOYAGE_DAILY_LIMIT=100
```

[采集脚本](travel_data.py) 首次运行自动建表。和风天气不可用时尝试 Open-Meteo。单个城市或线路更新失败时保留上次成功的快照。网页展示来源和北京时间。

```bash
cd /caoshutong/project2
.venv/bin/python travel_data.py weather
.venv/bin/python travel_data.py tickets
systemctl list-timers 'voyagemind*'
journalctl -u voyagemind-weather -u voyagemind-tickets -n 30
```

[systemd 单元](deploy/) 使用 voyagemind 用户和项目内的 .venv。确保 logs 目录可写，将单元复制到 /etc/systemd/system/，执行 `systemctl daemon-reload` 和 `systemctl enable --now voyagemind-{agents,app}.service voyagemind-{weather,tickets}.timer`。

浏览页面和定时采集不调用大模型。公开站按北京时间每天全站最多 100 轮问答，每次模型输出上限为 900 tokens。一次问答可能调用多次模型。勾选景点后直接提交所选资料，跳过意图识别。

## 快速体验景点问答

只体验景点推荐时，准备好 Python、Ollama 和两个本地模型即可。以下命令在 `VoyageMind/` 目录执行，使用 Bash 或 Zsh，验证环境为 Python 3.13。

### 1. 安装依赖

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

各模块使用同级普通导入，进入 `VoyageMind/` 目录即可启动，不需要设置 `PYTHONPATH`。每次新开终端时，进入项目目录并重新激活虚拟环境。

### 2. 准备模型

打开 Ollama 桌面应用，或在单独的终端运行 `ollama serve`。然后下载模型。

```bash
ollama pull bge-m3
ollama pull qwen2.5:3b
ollama list
```

BGE-M3 负责向量检索和答案相关性计算。使用云端对话与评审模型时，只需下载 BGE-M3，并在启动前完成下方的云端配置。

### 3. 启动一个入口

**网页端**

```bash
python app.py
```

打开 [http://localhost:8517](http://localhost:8517)。线上由 Caddy 将 `/project2/*` 转发到 8517 端口，通过 `SMARTVOYAGE_BASE_PATH=/project2` 指定子路径。

**命令行**

```bash
python main.py
```

输入 `cards` 查看服务卡片，输入 `quit` 退出。第一次检索会加载嵌入模型并构建内存索引。

**试问**　北京故宫只有半天，怎样少走回头路？

> 建议从午门沿中轴线向北依次游览太和殿、乾清宫和御花园，最后从神武门离开。这种路线能优先覆盖核心景观，有效减少在东西两侧来回折返的体力消耗。
>
> 检索资料：北京·故宫、北京·景山公园

示例取自 [Qwen3.7-Flash 实测记录](evaluation/samples.json)。页面列出送入模型的资料名称，每次生成的措辞可能不同。

## 模型配置

[配置入口](config.py) 读取根目录 `.env`，进程环境变量优先。默认通过 Ollama 的 OpenAI 兼容接口调用本地模型。设置 `CUSTOM_BASE_URL` 后，协调端和专家服务优先使用 Anthropic 兼容接口。

| 用途 | 环境变量 | 默认值或说明 |
| --- | --- | --- |
| OpenAI 兼容接口 | `SMARTVOYAGE_BASE_URL` | `http://localhost:11434/v1` |
| 对话模型与凭据 | `SMARTVOYAGE_MODEL`、`SMARTVOYAGE_API_KEY` | `qwen2.5:3b`、`ollama` |
| Anthropic 兼容接口 | `CUSTOM_BASE_URL`、`CUSTOM_MODEL`、`CUSTOM_API_KEY` | 使用该接口时三项均需设置 |
| 认证方式 | `CUSTOM_AUTH_MODE` | 默认为 `bearer` |
| Ollama 嵌入模型 | `SMARTVOYAGE_EMBED_MODEL` | `bge-m3` |
| RAGAS 评审模型 | `SMARTVOYAGE_JUDGE` | 云端默认沿用 `CUSTOM_MODEL`，本地默认使用 Ollama 的 `qwen2.5:3b` |

**复现云端评测**　将下方示例地址替换为自己的 Anthropic 兼容服务地址。密钥通过终端隐藏输入。下方命令在启动对应进程的终端执行。

```bash
export CUSTOM_BASE_URL="https://your-endpoint.example/apps/anthropic"
export CUSTOM_MODEL="qwen3.7-flash"
export CUSTOM_AUTH_MODE="bearer"
read -rs CUSTOM_API_KEY
export CUSTOM_API_KEY
```

输入密钥后按回车。切回本地时，执行以下命令并重启相关进程。

```bash
unset CUSTOM_BASE_URL CUSTOM_MODEL CUSTOM_AUTH_MODE CUSTOM_API_KEY SMARTVOYAGE_JUDGE
```

## 系统架构

```mermaid
flowchart TD
    UI["Streamlit / 命令行"] --> C["协调端 · LCEL 意图识别与问题改写"]
    C -->|attraction| R["RAG · 混合检索与生成"]
    R --> K["旅行资料 · guides.md"]
    C -->|A2A| W["天气专家 :5005"]
    C -->|A2A| T["票务查询专家 :5006"]
    C -->|A2A| O["模拟预订专家 :5007"]
    O -->|先查余票| T
    W --> WM["天气 MCP :8002"]
    T --> TM["票务 MCP :8001"]
    O --> OM["模拟预订 MCP :8003"]
    WM --> DB[("MySQL · travel_rag")]
    TM --> DB
```

- **意图识别**　[意图链](intent.py) 将上海时区的当前日期、最近六行对话和本轮问题传给模型，解析意图列表、各意图的改写问题及追问消息。
- **任务分发**　[协调端](coordinator.py) 按顺序处理意图。天气、查票和预订通过 A2A 发送任务，景点推荐直接调用本地 RAG。专家通过 `AgentCard` 和 `AgentSkill` 声明服务能力。
- **结构化查询**　[天气专家](a2a_server/weather_server.py) 和 [票务专家](a2a_server/ticket_server.py) 根据表结构、日期与对话生成 SQL。[解析器](utils/sql_output.py) 处理 Markdown 围栏、重复查询和模型续写的对话，再由 MCP 执行查询。两类持久化查询连接均启用 `autocommit`。
- **模拟预订**　[预订专家](a2a_server/order_server.py) 先请求票务专家查询余票，再选择火车票、机票或演唱会票工具。[预订工具](mcp_server/mcp_order_server.py) 返回模拟结果，未接入支付、真实出票或库存扣减。

## 启用天气、查票和模拟预订

### 准备 MySQL 演示数据

在 [config.py](config.py) 的 `Config.__init__` 中核对 `host`、`user`、`password` 和 `database`。默认数据库名为 `travel_rag`。生成天气数据时还需核对 [mock_weather_data.py](utils/mock_weather_data.py) 中独立的 `db_config`。

**仅在新建的演示环境中初始化。** [原始建表脚本](sql/sql_data.sql) 包含 `DROP DATABASE` 和 `DROP TABLE`。下方第一条命令会过滤这两条语句。若已有同名库，先核对现有表和数据，跳过已完成的步骤。两份票务脚本使用普通 `INSERT`，重复导入可能触发唯一键冲突。

```bash
sed '/^DROP /d' sql/sql_data.sql | mysql -u root -p
mysql -u root -p travel_rag < sql/insert.sql
mysql -u root -p travel_rag < sql/insert2.sql
python -m utils.mock_weather_data
```

- [票务样例一](sql/insert.sql) 包含虚构路线和演唱会数据。[票务样例二](sql/insert2.sql) 包含 2026 年 2 月的城际车次和航班。查询时使用样例日期。
- 天气脚本生成北京、上海、西安、广州和深圳从当天起 30 天的模拟天气。再次执行会更新相同城市、日期的部分字段。

### 按需启动服务

每条命令在独立终端运行。先启动所需的 MCP 工具，再启动对应的 A2A 专家，最后打开网页端或命令行。模拟预订同时依赖票务查询服务。

| 服务 | 启动命令 | 本机端口 |
| --- | --- | --- |
| 天气 MCP | `python -m mcp_server.mcp_weather_server` | 8002 |
| 票务 MCP | `python -m mcp_server.mcp_ticket_server` | 8001 |
| 预订 MCP | `python -m mcp_server.mcp_order_server` | 8003 |
| 天气专家 | `python -m a2a_server.weather_server` | 5005 |
| 票务查询专家 | `python -m a2a_server.ticket_server` | 5006 |
| 预订专家 | `python -m a2a_server.order_server` | 5007 |

可用 `curl http://127.0.0.1:5006/.well-known/agent.json` 检查票务专家的服务卡片。MCP 工具使用 Streamable HTTP，路径为 `/mcp`。

| 试问 | 可核对的结果 |
| --- | --- |
| 明天北京天气怎么样？顺便推荐一条故宫半日路线。 | 模拟天气和带资料来源的游览建议 |
| 查 2026 年 2 月 6 日从西安到北京的火车票。 | 样例车次 G870 |
| 查 2026 年 2 月 4 日从西安到北京的机票。 | 样例航班 MU2265 |

## RAG 检索与知识库维护

[旅行资料](rag/guides.md) 收录 9 座城市的 38 个景点，共 114 条游览建议。运行 `python utils/collect_guides.py` 从[携程景点列表](https://you.ctrip.com/sight/hangzhou14.html)等公开页面提取所在区域、景区等级和游览主题，保留来源与采集日期，按链接更新 [199 条采集记录](rag/places.json)。按城市和名称合并后共 224 个父块、612 个子块，覆盖 21 城。别名可能对应同一景点。

[检索模块](rag/__init__.py) 使用以下流程。

1. **父子分块**　每个景点的全文是一个父块。正文每个非空行是一条子块，索引时拼入城市和景点名。
2. **混合检索**　问题包含库内城市名时限定候选城市。BM25 使用中文双字词匹配，保留正分结果。BGE-M3 使用归一化向量计算余弦相似度，保留大于 0.45 的结果。每路最多召回 10 个子块。
3. **排名融合**　对每个子块累加两路的倒数排名分数 `1 / (60 + rank)`。按融合分降序回溯父块，同一景点只保留排名最高的命中。
4. **生成回答**　明确点名的景点优先，默认取两个父块，点名三个时取三个。将父块全文，连同改写后的问题交给模型。检索为空时提示补充城市或景点，跳过生成。

线上轻量模式将 BGE-M3 换为同义词扩展的 2,048 维哈希向量，保留 BM25 与 RRF。

新增资料时，沿用一级标题表示城市、二级标题表示景点的格式。每条建议独占一行。文件内容变化后，下次查询会重建进程内索引。

```markdown
# 杭州

## 西湖
第一次游西湖，建议由断桥沿白堤走到孤山，再到曲院风荷看湖景。
带长辈可只走断桥至平湖秋月这一段，沿湖休息。
```

## 评测结果与复现

### RAG 检索和生成

下表为扩库前 32 条手写景点资料的历史结果。扩库后重新运行会使用当前索引，线上轻量模式尚未复测 RAGAS。

[30 条自建问题](evaluation/questions.tsv) 均有库内答案，每题标注参考答案和目标景点。生成阶段只将问题用于检索，模型根据实际召回的资料回答。该评测直接调用 RAG 模块，绕过意图识别。Qwen3.7-Flash 同时担任生成模型和评审模型，嵌入模型为 BGE-M3，RAGAS 版本为 0.4.3。

| 指标 | 实测值 | 含义 |
| --- | ---: | --- |
| Hit@1 | 96.7%（29/30） | 目标景点排在首位 |
| Hit@2 | 100%（30/30） | 前两条资料中包含目标景点 |
| 答案相关性 | 0.703 | 由回答反推问题，与原问题计算语义相似度，`strictness=1` |
| 上下文精确率 | 0.983 | 评估有助于回答问题的资料是否排在前面 |
| 上下文召回率 | 1.000 | 评估检索资料对参考答案的覆盖程度 |
| 忠实度 | 0.874 | 评估回答中的陈述能否从检索资料得到支持 |

四项 RAGAS 指标各有 30 个有效分数。可按问题对照 [实际召回资料与回答](evaluation/samples.json) 和 [逐题评分](evaluation/ragas_results.json)。[本地 Qwen2.5-3B 评测记录](evaluation/qwen2.5-3b/) 单独归档。

### 意图识别

[24 条用例](evaluation/intent_eval.py) 包含 14 条单意图和 10 条组合意图。每题使用独立会话，串行调用共享的 LCEL 意图链。Qwen3.7-Flash 的意图集合完全匹配率为 **95.8%（23/24）**，micro-F1 为 **0.986**，P50 / P95 为 **0.96 / 1.72 秒**。

计时覆盖意图模型调用与解析，后续检索、专家调用和回答生成另计。超时上限为 30 秒，关闭重试，失败按空集合计分。本次调用错误为 0。唯一误判发生在购买演唱会门票时，模型同时预测了查票和预订，标注只包含预订。详见 [意图评测明细](evaluation/intent_results.json)。

### 运行测试

在项目目录激活虚拟环境。回归测试可离线运行。模型评测需要相应的模型服务，使用项目自带样本即可执行。

```bash
# 离线回归测试
python -m unittest discover -s test -p 'test_rag.py' -t test

# 依次生成 30 条回答、执行 RAGAS 评分
python -m evaluation.generate
python -m evaluation.ragas_eval

# 串行重测意图识别
python -m evaluation.intent_eval
```

重新生成会更新 `evaluation/samples.json`，意图评测会更新 `evaluation/intent_results.json`。保留历史结果时，先复制这两个文件和 `evaluation/ragas_results.json`。

[评分脚本](evaluation/ragas_eval.py) 逐项保存进度。样本文件哈希、评审模型、嵌入模型、RAGAS 版本和 `strictness` 一致时，再次运行只补评缺失或失败项。中断后直接重跑评分命令，避免重新生成样本。

## 常见问题

| 现象 | 排查方法 |
| --- | --- |
| `ModuleNotFoundError: No module named 'config'` | 在 `VoyageMind/` 目录下启动。`python -m` 形式要求当前目录是项目目录。 |
| 旅行资料服务暂不可用 | 执行 `ollama list` 确认 BGE-M3 已下载，并检查本地或云端对话模型配置。 |
| 票务查询无结果 | 对照两份 SQL 样例确认日期、城市和票种，再检查 5006 与 8001 端口对应的进程。 |
| 导入 RAGAS 时找不到 `langchain_community.chat_models.vertexai` | 在当前虚拟环境重新安装 [锁定兼容版本的依赖](requirements.txt)，确认 `langchain-community==0.4.1`。 |

## 界面设计

界面参考 [Anthropic frontend-design](https://github.com/anthropics/skills/blob/main/skills/frontend-design/SKILL.md)。[西湖横幅](assets/west-lake.jpg)使用 image_gen 生成，提示词如下。

> 杭州西湖旅行助手首页横幅，超宽幅全景，现代中国山水旅行海报，细腻纸纹与丝网印刷质感。左侧45%留白为极浅的雾白天空与湖面，右侧为层叠青绿远山、雷峰塔、柳树、小舟、飞鸟和一轮杏橙色太阳。主体集中在画面中间高度以适合横向裁切。无文字、无边框。
