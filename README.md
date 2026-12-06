# 电商经营分析 Agent

面向电商运营的自然语言数据分析项目：通过对话查询销售额、订单量和客单价，支持条件继承、多步比较，以及通过 Tavily MCP 搜索并读取公开网页。

基于 Python、DeepSeek Function Calling、BGE、SQLite、FastAPI 和 Streamlit；使用 Docker Compose 启动两个服务。当前主链路采用自主工具调用循环，仓库同时保留早期 LangGraph 工作流用于对比学习。

## 能做什么

- **自主选择工具**：读取数据说明、检索业务规则、执行 SQL、比较结果；开启联网后可搜索和读取网页。默认最多调用工具 8 次，工具反馈可用于修正 SQL。
- **连续问答**：最近最多 6 轮问答作为上下文，支持本地保存、恢复和清空会话；显式新条件优先。
- **结果可追溯**：展示 SQL、查询表格、规则来源与网页来源，支持下载本轮记录。
- **受控查询**：单条只读 SELECT、限定 sales 视图、行数和时间限制、错误分类与重复失败拦截。
- **证据检查**：拒绝引用本轮不存在的查询编号，并拦截部分没有 SQL 依据的数值回答，给模型纠正机会。
- **工程交付**：FastAPI 接口、Streamlit 页面、请求编号去重、本地日志和 Docker Compose 部署。

## 架构

```mermaid
flowchart TD
    UI[Streamlit 对话页面] --> API[FastAPI 会话接口]
    API --> Memory[最近 6 轮会话]
    API --> Agent[Function Calling 循环]
    Agent --> Rules[BGE 业务规则检索]
    Agent --> SQL[校验与只读 SQL]
    Agent --> MCP[Tavily MCP 搜索与读取]
    SQL --> DB[SQLite sales 视图]
    Agent --> Guard[证据检查与回答]
    Guard --> UI
```

`Function Calling` 由模型生成工具名称和参数，由 Python 程序校验并执行。模型不能自行直接访问数据库。MCP 用于连接 Tavily 远程工具；网页资料与内部销售数值分别取证。

## 快速启动：Docker

需要 Docker Desktop（Windows 使用 Linux 容器）以及用于首次准备数据的 Python 3.11。首次安装依赖、下载镜像和模型需要联网。模型 API 和可选的网页搜索在运行时也需要联网；BGE 嵌入在本地执行。

### 1. 下载代码和原始数据

克隆本仓库，或在 GitHub 点击 **Code → Download ZIP**，解压后进入包含 `compose.yaml` 的目录。

从 [UCI Online Retail 数据集页面](https://archive.ics.uci.edu/dataset/352/online+retail) 下载并解压 `Online Retail.xlsx`。本项目不附带原始 Excel、处理后的数据库或模型权重。

数据集为英国在线零售商的交易明细；原始文件含 541,909 条记录。项目采用日期 2010-12-01 至 2011-12-09，2011 年 12 月不完整。销售金额单位为英镑。

### 2. 一次性准备文件

在项目根目录运行，下面是 Windows PowerShell 示例：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pandas==3.1.1 openpyxl==3.1.5 huggingface-hub==2.5.0
.\.venv\Scripts\python.exe scripts/prepare_project.py --excel "D:\Downloads\Online Retail.xlsx" --download-model
```

把示例中的 Excel 路径换成自己的实际路径。Linux/macOS 对应的 Python 路径是 `.venv/bin/python`。此处只在宿主机安装首次准备数据和模型的三个依赖；完整应用依赖由 Docker 从 `requirements.txt` 安装。

脚本创建数据和日志目录、生成 `.env` 模板、构建 SQLite 数据库，并下载固定版本的 BGE 模型。已有数据库和 `.env` 会保留；已有不同 Excel 不会被覆盖。模型下载失败时，可重新执行 `--download-model`。

已有本项目本地数据库和 `models` 缓存时，可以复制到当前项目相同相对路径，再运行：

```powershell
python scripts/prepare_project.py
```

准备脚本检查文件是否就绪；BGE 模型真正能否加载还需通过首次规则检索验证。

### 3. 本地填写配置

打开自动生成的 `.env`，填写自己的配置：

```dotenv
DEEPSEEK_API_KEY=replace_with_your_key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
TAVILY_API_KEY=
```

模型名称按自己账户可用型号填写。当前调用代码使用 DeepSeek 的 `thinking` 扩展参数；更换其他供应商时需要适配。Tavily 密钥可留空，页面关闭联网搜索即可。**不要把填写后的 `.env` 上传到 GitHub。**

### 4. 构建与启动

```powershell
docker compose up -d --build
docker compose ps
```

- 对话页面：[http://127.0.0.1:8502](http://127.0.0.1:8502)
- 接口文档：[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- 配置状态：[http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)

API 根路径 `/` 没有页面，直接访问可能显示 `Not Found`。`/health` 表示进程和配置状态，不代表模型调用、模型缓存或数据库均验证成功。

后台启动后可以关闭命令行窗口；使用时电脑和 Docker 引擎需要保持运行。常用命令：

```powershell
docker compose up -d          # 下次启动，无代码变化
docker compose logs --tail 80 # 查看近期日志
docker compose down          # 停止，不删除宿主机数据
```

改动 Python 代码后重新运行 `docker compose up -d --build`。模型、数据库和会话目录通过宿主机挂载保存；`.env`、数据库及模型只读挂载到 API 容器。

## 演示问题

1. `2011年10月英国的订单量是多少？` → 参考结果为 1,811 单。
2. `那法国呢？` → 继承日期和指标，参考结果为 35 单。
3. `比较2011年10月法国和德国的正向销售额，以德国为基准。`
4. `英国的订单量是多少？` → 在无日期上下文的新会话中，应先澄清日期。
5. `2011年10月法国的利润是多少？` → 数据不支持利润，应明确说明。
6. 勾选联网：`搜索并读取 UCI Online Retail 官方页面，核对数据覆盖日期。`

参考数字对应本仓库定义的 `sales` 视图；更改清洗口径后需要重新核对。

## 其他程序调用

后端启动后，通过 HTTP 调用，不必启动 Streamlit：

```python
import json
import urllib.request
from uuid import uuid4

payload = {
    "session_id": "demo",
    "request_id": uuid4().hex,
    "question": "2011年10月英国的订单量是多少？",
    "enable_web": False,
}
request = urllib.request.Request(
    "http://127.0.0.1:8000/chat",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(request, timeout=330) as response:
    print(json.load(response)["answer"])
```

同一 `session_id` 继承历史。重试同一个请求要保留 `request_id`、问题和联网设置；新问题使用新编号。当前后端单任务执行，已有任务时返回 409。会话读取和清空接口见 `/docs`。

## 验证与结果

50 条人工编写的业务规则检索题，使用同一知识库和 Top-K=4：

| 检索方式 | Hit@1 | Hit@4 | MRR@4 |
| --- | ---: | ---: | ---: |
| TF-IDF | 64% | 96% | 0.767 |
| BGE | 78% | 94% | 0.850 |
| RRF 融合 | 74% | 96% | 0.840 |

BGE 的第一条命中表现更好，因此作为默认方案；RRF 保留为实验对比。该集合是开发检查集，不是独立盲测，也不代表 SQL 或最终回答准确率。

本地 Docker 回归记录：10 项自动检查通过、0 项失败，另 3 项澄清/拒答案例经人工复核。SQL 索引在同一 Windows 数据库副本的三次测量中，将英国订单量查询中位数从约 158 ms 降至约 9 ms；这不是模型端到端耗时。

可复现命令、指标定义和验证范围见 [验证说明](docs/EVALUATION.md)。公开检索样例及报告位于 `examples/`，不包含真实用户会话日志。

## 目录与开发

| 路径 | 用途 |
| --- | --- |
| `agent_api.py` / `agent_web.py` | FastAPI 后端 / Streamlit 对话页面 |
| `scripts/run_tool_agent.py` | 工具调用循环及预算控制 |
| `scripts/agent_tools.py` | 数据说明、规则检索、SQL 和比较工具 |
| `scripts/tavily_mcp_bridge.py` | Tavily MCP 搜索、来源筛选、读取网页 |
| `scripts/run_chat_agent.py` / `web_agent_service.py` | 会话记忆与服务层 |
| `scripts/evidence_guard.py` | 回答证据检查与模型反馈 |
| `scripts/ask_data.py` / `query_database.py` | SQL 校验 / 只读执行 |
| `scripts/vector_retrieval.py` / `hybrid_retrieval.py` | BGE 检索 / RRF 实验 |
| `knowledge/` | 指标定义、字段与分析规则 |
| `requirements.txt` / `requirements-dev.txt` | 应用与数据准备依赖 / 开发及可选旧工作流依赖 |
| `tests/` / `examples/` | 无网络测试 / 公开检索评估样例 |
| `app.py` / `scripts/workflow_agent.py` | 早期 LangGraph 工作流，对照实现 |
| `data/` / `models/` / `reports/` | 本地生成，Git 忽略 |

不使用 Docker 的开发方式见 [本地开发说明](docs/DEVELOPMENT.md)。

## 当前边界

- 适合本地单用户演示，默认只绑定回环地址；没有账号鉴权、租户权限或生产级并发控制。
- 证据检查是规则启发式检查，不能证明每个数字、查询条件及网页陈述都正确，仍需复核 SQL 和来源。
- 最近 6 轮是有长度上限的短期会话记忆，没有长期记忆检索或历史自动摘要；历史工具结果不直接复用。
- BGE 模型和知识向量在进程内缓存，重启后重新编码知识段落；未使用向量数据库。
- 网页来源筛选和 URL 限制不能保证外部内容正确，也不是完整的网络访问沙箱。
- 数据没有成本、利润、广告投入或完整退款信息，不能据此解释业务变化的真实原因。

## 数据与模型来源

原始数据：[UCI Online Retail](https://archive.ics.uci.edu/dataset/352/online+retail)，引用 Chen, D. (2015). Online Retail [Dataset]. UCI Machine Learning Repository，DOI `10.24432/C5BW33`。数据与模型的许可及使用条件以各自原始页面为准。

嵌入模型：[BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5)。仓库仅提供下载和使用代码，不分发数据集、模型权重或 API 密钥。
