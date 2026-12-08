# 运行与部署

## 本机启动

按 README 创建 Python 3.11+ 环境并安装 `.[dev]`。`.env.example` 是无密钥模板；
复制为 `.env` 后填写模型配置，通过 `uvicorn --env-file .env` 加载，模块不会自行搜索并读取其他项目的密钥。

```powershell
.\.venv\Scripts\python.exe -m customer.deployment_check
.\.venv\Scripts\python.exe -m uvicorn customer.app:app --env-file .env --host 127.0.0.1 --port 8111
```

`deployment_check` 会启动真实 MCP 子进程、发现工具并调用临时模拟数据，无需 GPU 或模型 API。
MCP 固定为 1.30.0；不要单独升级至 2.x 后继续运行 v1 的 FastMCP 代码。

## 配置变量

| 变量 | 作用 |
| --- | --- |
| `MODEL_BASE_URL` / `MODEL_API_KEY` / `MODEL_NAME` | 服务端 OpenAI 兼容模型接口 |
| `MODEL_BACKEND` | `openai` 使用 JSON 模式；`vllm` 使用本项目适配的旧版 guided_json 协议 |
| `ALLOW_PAID_API` | 设为 `1` 才允许配置的非本机共享模型；开启公网模式不会覆盖此开关 |
| `PUBLIC_DEMO_MODE` | `1` 启用口令/额度/BYOK，并在未配置嵌入模型时允许 BM25 轻量模式 |
| `DEMO_ACCESS_CODE` | 可选共享体验口令；留空表示无需口令 |
| `DEMO_DAILY_LIMIT` / `DEMO_MAX_CONCURRENT` | 单实例共享存储下的日调用额度和并发限制，默认 30 / 2 |
| `DEMO_RUNTIME_DIR` | 可写运行目录；用于配额和运行记录 |
| `EMBED_MODEL` | 本地 BGE 模型目录；完整检索需安装 `.[retrieval]` |
| `ADMIN_TOKEN` | 非公网模式下审批/规则操作的管理员令牌 |

BYOK 只在请求处理期间使用，地址需通过 HTTPS 白名单及公网 IP 校验。
它不消耗共享模型日额度，但仍受并发限制。应用不把模型 Key 写入日志或 SQLite。

## Docker / ModelScope

```powershell
docker build -t rizhi-cs-agent:local .
docker run --rm -p 7860:7860 --env-file .env rizhi-cs-agent:local
```

镜像默认监听 `0.0.0.0:7860`，可用 `PORT` 修改；健康检查路径 `/health`。
构建时安装 CPU PyTorch、检索依赖并下载 BGE 模型，首次构建需要网络和下载时间；
不包含 Qwen 权重，生成模型由外部接口提供。
如果 `.env` 中有空的 `EMBED_MODEL`，会覆盖镜像的默认 BGE 路径；容器完整检索请删除该空行或填 `/app/models/bge-small-zh-v1.5`。

ModelScope 选择 Docker 方式导入仓库，在平台环境变量中设置模型和口令。
日智客服同时设置 `RERANK_MODEL=/app/models/bge-reranker-base`；MKT 可设置 `SOLVER_BACKEND=highs`。
不要把 `.env` 写入 Dockerfile、仓库或前端。
`.dockerignore` 与显式 COPY 仅用于构建上下文控制，不代替发布前的密钥扫描。

旧的两文件上传包不会因 GitHub 推送自动更新；需基于当前源码重新打包并构建。
本次维护通过 Python/MCP 与协议回归测试，不将其表述为已经验收所有云平台的容器部署。

## 模型与运行边界

- 仓库按源码 checkout 运行；数据和 Web 文件位于仓库根目录，不把 wheel 安装视作完整独立发行包。
- 本项目的 `vllm` 适配针对历史 0.7.3 的 `guided_json` 协议；切换其他服务版本前应检查其结构化输出 API。
- 推荐单实例演示。SQLite 配额、检查点或经验只有在共享同一存储时才共享；多副本需要外部状态存储与完整鉴权。
- 对话出现节点进度，但没有结果时，前端会报告提前断流，不自动重放可能产生写入的操作。
- 历史统计位于 `reports/benchmark_snapshot.json`；新实验写入新目录，避免覆盖冻结结果。

客服会话默认 24 小时有效；原始会话凭证仅存在浏览器内存，数据库保存哈希。会话恢复和审批恢复还依赖同一 runtime 下的 LangGraph 检查点。
检索消融入口：`python -m evaluation.run --experiment E1 --output reports/run-retrieval`，需要配置真实 BGE/重排模型。其他实验是否调用生成模型需按 `evaluation/run.py` 对应分支检查。
