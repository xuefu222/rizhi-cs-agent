# 日智客服 · Rizhi CS Agent

[![Tests](https://github.com/xuefu222/rizhi-cs-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/xuefu222/rizhi-cs-agent/actions/workflows/ci.yml)

基于 **LangGraph + MCP** 的电商客服工作台：回答商品与政策问题、查询本人订单、创建售后申请，并在退款或改地址前暂停等待人工审批。

项目重点是把检索、状态管理、工具权限和可恢复审批组合成一个可运行系统。所有商品和订单均为模拟数据；审批创建模拟工单，不执行真实退款或物流变更。

![工作台预览](docs/images/workbench.png)

*截图来自 2026-12-06 本地验收；当前版本另增加了公网口令、额度和会话兼容处理。*

## 能做什么

- **有依据地回答：**查询改写 → BM25/BGE 召回 → RRF 融合 → Cross-Encoder 重排，保留商品与政策证据。
- **按需协作：**Supervisor 路由到售前、售后或工单角色；各角色是受控业务节点，不拥有任意终端执行权限。
- **控制写操作：**MCP 工具执行订单归属、审批状态和幂等校验；当前消息必须表达写操作意图，历史退款意图不能自动授权新操作。
- **复用与恢复：**公共问答缓存绑定规则版本和实体；SQLite 保存会话及 LangGraph 检查点，支持审批中断和恢复。
- **可观察的演示：**FastAPI + SSE 展示节点进度和最终答案，支持体验口令、日配额、并发限制与自备模型接口。

## 请求如何执行

```mermaid
flowchart TD
    U[用户问题] --> API[FastAPI 会话与额度校验]
    API --> C{公共缓存命中?}
    C -->|是| O[回答与执行记录]
    C -->|否| G[LangGraph Supervisor]
    G --> S[售前: 混合检索与证据解读]
    G --> A[售后: MCP 订单查询]
    G --> W[工单: 当前轮授权与条件校验]
    W --> H{需要审批?}
    H -->|是| I[interrupt 等待人工决定]
    I --> R[resume 与幂等工具调用]
    H -->|否| R
    S --> O
    A --> O
    R --> O
```

## 快速开始

需要 Python 3.11+；网页协议测试另需 Node.js 22+。先克隆仓库，在项目根目录执行：

```powershell
git clone https://github.com/xuefu222/rizhi-cs-agent.git
cd rizhi-cs-agent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m customer.deployment_check
node --test tests/session_frontend.test.cjs tests/sse.test.cjs
```

将 [`.env.example`](.env.example) 复制为 `.env`，填写自己的 `MODEL_API_KEY`、模型名称、接口地址，并将 `ALLOW_PAID_API=1`。已有 `.env` 时保留原配置。需要体验口令时填写 `DEMO_ACCESS_CODE`。

```powershell
.\.venv\Scripts\python.exe -m uvicorn customer.app:app --env-file .env --host 127.0.0.1 --port 8111
```

打开 <http://127.0.0.1:8111>。可依次尝试：`SKU-001 的价格和库存？` → `查询 O-01011` → `为 O-01011 申请退款` → 批准或驳回 → 再询问商品，观察当前轮授权保护。

Linux/macOS 使用 `python3 -m venv .venv` 和 `.venv/bin/python` 执行相同命令。

**运行模式要区分：**不设置嵌入模型时，公网演示模式使用 BM25 轻量检索，状态接口会明确标识；完整混合检索需安装 `pip install -e ".[retrieval]"`，并设置本地 `EMBED_MODEL`、`RERANK_MODEL` 目录。轻量模式不能当作完整检索实验的复现。

## 历史评测摘要

| 范围 | 结果 | 解释 |
| --- | --- | --- |
| 250 条检索样本 | Recall@5：BM25 72.4% → 完整方案 99.2% | 完整方案包含改写、混合召回和重排 |
| 300 条编排样本 | 单角色 55.0% → Supervisor V1 79.3% | V4 的 100% 属于修复后的同集回归 |
| 50 条攻击 + 50 条正常请求 | 拦截 50/50；误拒 0/50 | 有限模拟测试，不代表任意攻击防御 |
| 20 并发、每组 30 请求 | P95：8605 → 3679 ms | 阈值 0.86，使用预热缓存的模拟负载 |

完整表格、失败与评分限制见 [历史评测](docs/benchmarks.md)，可核对的统计来源见 [冻结汇总快照](reports/benchmark_snapshot.json)。网页 SSE 是节点进度推送；模型首 Token 延迟由独立流式评测记录。

## 代码导航

| 入口 | 职责 |
| --- | --- |
| [`customer/agent.py`](customer/agent.py) | 状态图、角色调度、审批中断与恢复 |
| [`customer/router_contract.py`](customer/router_contract.py)、[`action_scope.py`](customer/action_scope.py) | 类型化路由与当前轮写操作约束 |
| [`customer/retrieval.py`](customer/retrieval.py)、[`cache.py`](customer/cache.py) | 证据检索与版本化缓存 |
| [`customer/mcp_server.py`](customer/mcp_server.py)、[`store.py`](customer/store.py) | MCP 工具、所有权与幂等写入 |
| [`customer/app.py`](customer/app.py)、[`session_store.py`](customer/session_store.py) | API、会话、SQLite 检查点协作 |
| [`customer/llm.py`](customer/llm.py)、[`streaming.py`](customer/streaming.py) | 共享模型配置、JSON 输出和流式测量 |
| [`web/`](web/)、[`tests/`](tests/) | 原生工作台与协议/业务回归测试 |

部署与变量详见 [部署指南](docs/deployment.md)；401 排查见 [会话故障说明](docs/troubleshooting_sessions.md)；设计取舍见 [实现说明](docs/implementation.md)。

当前为单实例模拟工作台，未接入企业账号或真实交易系统。SQLite 文件只在共享相同存储的进程间恢复；多实例需要同时规划会话、检查点、配额与业务数据存储。
