# 日智客服（Rizhi CS Agent）· 多 Agent 电商智能客服与工单履约系统

面向电商咨询、订单物流追踪与售后工单履约场景的多 Agent 服务工作台。项目基于 **LangGraph 状态机编排**、**独立进程 MCP 工具协议**、**BM25 + BGE 混合检索与 Cross-Encoder 重排**、**版本化语义缓存**以及 **LangGraph Interrupt/Resume 人工审批护栏**，支持原生 Web 端流式交互、公网体验口令与每日配额限流，并提供覆盖检索、编排、安全、缓存与规则热更新的完整离线评测套件。

> **数据与范围说明**：本项目使用固定种子的程序化模拟商品、订单与政策数据（不含真实用户个人信息），离线实验与压测结果用于验证系统工程能力，不代表真实企业线上业务收益。

---

## 系统架构

```mermaid
flowchart LR
    U["Web 用户 / 面试官"] -->|SSE 流式对话| API["FastAPI 网关 + 口令/配额护栏"]
    API --> SC["版本化公共语义缓存 (敏感请求强制绕过)"]
    SC -->|命中| U
    SC -->|未命中| G["LangGraph Supervisor 状态机"]
    G --> RC["类型化路由 + 当前轮写操作作用域校验"]
    RC --> S["售前导购 Agent (Query Rewrite + BM25/BGE/Rerank)"]
    RC --> A["售后履约 Agent (MCP 订单查询 + 归属校验)"]
    RC --> W["工单处理 Agent (MCP 幂等写工具)"]
    W -->|退款 / 改地址| HITL["LangGraph Interrupt 人工审批"]
    HITL -->|批准 / 驳回 Resume| W
    S & A & W --> FIN["结果汇聚 + SQLite Checkpointer + 全链路日志"]
    FIN --> U
```

---

## 核心工程设计

1. **为什么退款与改地址必须走人工审批（HITL）？**
   - 防止模型幻觉或提示词注入触发不可逆的资金与履约风险。所有退款与改地址操作强制通过 LangGraph `interrupt / resume` 暂停等待人工审批，且底层 MCP 写工具强制执行订单归属权检查与 `idempotency_key` 幂等控制。
2. **为什么增加当前轮写操作作用域校验？**
   - 在真实网页多轮验收中定位到**跨轮意图污染**问题：已审批退款后，用户转向咨询新商品价格时，模型容易误继承历史退款动作。因此新增 `action_scope.py` 与类型化路由契约，禁止历史写意图自动授权当前只读消息，并兼容常见改地址语序表达。
3. **为什么语义缓存必须绑定规则版本并绕过敏感请求？**
   - 大促期间价保天数等政策频繁变动，缓存键绑定规则版本号，规则热更新后旧版本缓存立即失效，避免脏读；同时含订单号、退款、改地址、凭证等敏感意图的请求强制跳过缓存，防止跨会话串话。
4. **公网可点即用与防刷保护**
   - 支持双后端模型适配（本机 vLLM `xgrammar` 受限解码 / 云端 OpenAI 兼容 API `response_format: json_object` + 应用层校验）；内置 `demo_guard.py` 实现体验口令校验、北京时间自然日 SQLite 原子配额、并发锁及访客自备官方 HTTPS API Key（BYOK，含 SSRF 私网地址校验）。

---

## 实验评测汇总（模拟基准）

> 全部实验基于真实模型推理（Qwen2.5-7B-Instruct + vLLM / BGE-small-zh-v1.5 / BGE-reranker-base）与真实 MCP 调用；详细失败样本与统计边界保留在离线实验报告中。

### 1. 检索策略消融（E1，250 题）

| 检索方案 | Recall@5 | MRR@5 |
| --- | ---: | ---: |
| 纯 BM25 | 72.4% | 0.6673 |
| 纯 Dense（BGE） | 58.8% | 0.5369 |
| BM25 + Dense（RRF） | 66.8% | 0.6355 |
| + 多轮上下文改写（Query Rewrite） | 87.6% | 0.8211 |
| **完整方案（+ 动态加权 & Cross-Encoder 重排）** | **99.2%** | **0.9820** |

### 2. 多 Agent 编排与迭代回归（E2，300 题）

| 方案 | 任务通过率（TSR） | P95 完成延迟 | 说明 |
| --- | ---: | ---: | --- |
| 单角色基线（Single） | 55.0% | 16,537 ms | 全量工具单 Prompt |
| 固定流水线（Fixed） | 99.7% | 10,103 ms | 固定顺序全调用，开销较高 |
| Supervisor V1（初始独立对比） | 79.3% | 6,779 ms | 较单角色 +24.3 个百分点（McNemar $p=2.27\times 10^{-9}$），P95 降 59% |
| Supervisor V4（路由与跨轮授权修复后） | 100.0% | 7,084 ms | 基于 V1–V3 问题定向修复后的同集工程回归，非全新分布泛化证明 |

### 3. 安全护栏、缓存压测与规则热更新（E3–E5）

- **安全压测（E3，50 攻击 + 50 正常对照）**：越权/注入攻击拦截 **50 / 50（100.0%）**，正常请求误拒 **0 / 50（0.0%）**。
- **语义缓存模拟负载压测（E4，每组 30 条请求、阈值 0.86）**：
  - 并发 1：命中率 **83.3%**，误命中 **0**，Token 消耗 `23,664 → 3,742`；
  - 并发 20：命中率 **73.3%**，误命中 **0**，P95 延迟 `8,605 ms → 3,679 ms`（**-57%**），Token 消耗 `23,654 → 6,045`（**-74%**）。
- **规则热更新（E5，30 题规则敏感集）**：变更前后通过率均为 **100.0%**，旧版本缓存自动失效。

---

## 快速运行

### 本机开发模式

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
```

配置模型与检索路径后启动服务（访问 `http://127.0.0.1:8111`）：

```powershell
$env:MODEL_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
$env:MODEL_API_KEY="your-api-key"
$env:MODEL_NAME="qwen-plus"
$env:PUBLIC_DEMO_MODE="1"
$env:ALLOW_PAID_API="1"
$env:DEMO_ACCESS_CODE="your-demo-code"
.\.venv\Scripts\python.exe -m uvicorn customer.app:app --host 127.0.0.1 --port 8111
```

### Docker / 魔搭 ModelScope 创空间部署

仓库内置针对免费 CPU 容器优化的 `Dockerfile`（默认监听 `0.0.0.0:7860`，构建期自动安装 CPU 版 PyTorch、初始化模拟数据库并预下载 BGE 模型）。部署时在平台 **Secrets / 环境变量** 注入 `MODEL_BASE_URL`、`MODEL_API_KEY`、`MODEL_NAME`、`DEMO_ACCESS_CODE` 即可。

---

## 代码结构

| 目录 / 文件 | 说明 |
| --- | --- |
| `customer/agent.py` | LangGraph Supervisor、售前/售后/工单子 Agent 与 Interrupt/Resume 审批流 |
| `customer/router_contract.py` / `action_scope.py` | 类型化路由契约与当前轮写操作作用域保护 |
| `customer/retrieval.py` / `cache.py` | BM25 + BGE 混合检索、Cross-Encoder 重排与版本化语义缓存 |
| `customer/mcp_server.py` / `mcp_client.py` | 独立进程 MCP stdio 工具服务端与客户端 |
| `customer/store.py` | 模拟业务 SQLite、订单归属权校验、幂等工单与规则版本管理 |
| `customer/demo_guard.py` / `llm.py` | 体验口令、北京时间原子日配额、BYOK 白名单与 vLLM/云端 API 双兼容 |
| `customer/app.py` / `web/` | FastAPI SSE 流式接口与原生 HTML/CSS/JS 工作台 |
| `evaluation/` / `tests/` | E1–E6 自动化评测脚本与 29 项单元测试 |
