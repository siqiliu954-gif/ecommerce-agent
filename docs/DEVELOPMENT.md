# 本地开发

在项目根目录使用 Python 3.11。Docker 与本地服务不要同时占用 8000、8502 端口。

## 不用 Docker 启动

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -r requirements.docker.txt -r requirements.setup.txt
.\.venv\Scripts\python.exe scripts/prepare_project.py --excel "D:\Downloads\Online Retail.xlsx" --download-model
```

填写 `.env` 后运行：

```powershell
.\.venv\Scripts\python.exe start_agent.py --check
.\.venv\Scripts\python.exe start_agent.py
```

启动器管理 FastAPI 和 Streamlit 两个子进程；此方式需要保持启动器终端运行。按 Ctrl+C 停止它创建的服务。若端口已占用，先检查已有 Docker 或终端服务；启动器不会结束已有进程。

只需要终端聊天：

```powershell
.\.venv\Scripts\python.exe scripts/run_chat_agent.py --local --session demo
```

`--local` 使用四个本地工具，不连接 Tavily。主网页的联网模式增加 `web_search` 和 `read_webpage`；默认的 8 是每次任务的工具调用预算，不是工具数量。

## 早期工作流

`app.py`、`scripts/workflow_agent.py` 保留早期 LangGraph 固定流程，用于说明从工作流到自主工具循环的演进。当前 Compose 不启动该页面。

如需运行，先在完整本地环境中安装：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.workflow.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8503
```

旧脚本 `ask_data.py`、`summarize_result.py` 等仍被主链路或早期流程复用，因此保留相对路径，避免整理目录导致导入失效。

## SQL 口径

原始 Excel → `retail_raw` → `sales` 视图。

- 原始表保留全部行，并标记取消交易和重复明细。
- `sales` 排除取消交易、非正数量、非正单价及缺失日期。
- 默认保留重复明细。正向销售额为 `SUM(quantity * unit_price)`，订单量按 `invoice_no` 去重。
- SQL 月份过滤采用左闭右开，例如 `>= '2011-10-01' AND < '2011-11-01'`。
- 数据说明部分信息是当前数据集的固定描述，换数据集时必须同步修改，不能只替换数据库文件。

新建数据库已含国家/日期覆盖索引。已有数据库如需迁移，先停止使用该数据库的服务，再查看：

```powershell
python scripts/optimize_database.py --help
```

只有明确使用 `--apply` 才会应用索引迁移；工具会备份。备份不进入 Git。

## 公开仓库文件规则

`.gitignore` 排除 `.env`、`data/`、`models/`、`reports/`、`archive/`、IDE 配置与缓存。公开评估材料放 `examples/`，实际会话与请求记录仍写入被忽略的 `reports/`。

不要用 `git add -f` 强行加入被忽略的密钥、原始文件或日志。忽略规则只影响未跟踪文件；若将来误提交密钥，应立即撤销该密钥，并处理 Git 历史。
