# 2026-12-08：页面可打开，但 /chat 返回 401

## 已知事实与判断边界

日志已出现 `Application startup complete`，静态资源、`POST /sessions`、
`GET /policy` 和 `GET /demo/status` 均返回 200；此前的 MCP 2.x 启动错误已消失。
当前阻断发生于应用的会话鉴权阶段：`POST /chat` 返回 401。
仅凭访问日志不能区分请求头丢失/改写、内存会话丢失或旧脚本缓存。

旧实现只从 Authorization 读取凭证，且把会话保存在 Python 进程内的字典中。
新实现针对这两项已确认的代码弱点进行了兼容性修复，未绕过鉴权。

函数计算官方文档说明 HTTP 调用一般透传请求；不能断言平台必然删除 Authorization：
https://help.aliyun.com/zh/functioncompute/web-functions

## 修复内容

- 网页在 JSON 正文及 `X-Session-Token` 中传递应用会话凭证，不占用平台的 Authorization。
- 服务端优先验证应用凭证；继续支持原有 Bearer 客户端。正文与专用请求头冲突时拒绝。
- SQLite 保存凭证哈希、模拟用户、LangGraph 线程和最近 20 条历史消息，默认有效期 24 小时。
  不保存原始凭证、体验口令或自备模型 Key。
- 会话失效时页面重新建立会话，并要求用户重新发送；不自动重放聊天或审批。
- 401 日志只输出 `session_missing`、`session_expired`、`session_conflict` 等原因码及进程号。
- HTML 禁止缓存，脚本增加版本参数，避免加载旧的认证逻辑。

`DEMO_SESSION_PATH` 可指定会话 SQLite 文件。默认与演示 runtime 位于同一目录。
持久化仅保证访问同一文件的进程可恢复会话；独立容器若不共享文件不会因此自动共享状态。
本演示建议使用单实例。多实例需要同步迁移会话、检查点、业务数据和额度存储，不能只共享会话文件。

## 更新方式

同时覆盖上传 `output/deploy/rizhi-cs-upload` 中的 Dockerfile 与 app_bundle.tar.gz，
重新构建，随后重新打开页面。模型与口令环境变量沿用现有配置。
`/invoke`、`/service/status` 的 404 不是此次 /chat 401 的直接原因；
应用健康检查路径为 `/health`，不要通过给所有探测路径返回 200 来掩盖问题。

## 本地验证

在项目目录运行 `python -m pytest -q` 和 `node --test tests/session_frontend.test.cjs`。
新增验证覆盖无 Authorization、Authorization 被替换、旧客户端、错误凭证、
口令校验与审批、跨进程会话恢复、过期、秘密字段排除，以及前端不会自动重放请求。
HTTP 层测试使用模拟模型结果，不消耗云端 API 费用；原有测试保留真实 MCP 启动与调用。
本地通过不等于已验证云端重新构建后的效果。
