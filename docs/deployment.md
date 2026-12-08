# 本地与容器运行

先按 README 安装并启动本地工作台。推理服务、BGE 嵌入模型必须另外准备；Dockerfile 不包含模型权重、密钥或云服务余额。

本轮实际验证方式是原生 Python FastAPI 服务。检查发现本机 Docker 引擎未运行，因此以下镜像文件只交付构建配置，尚未完成容器运行验收。

## Linux 容器示例

宿主机 vLLM 已在 127.0.0.1:8100 提供模型 qwen-base，BGE 模型位于 /srv/models，项目 data 目录包含生成好的模拟数据。host 网络只适用于本示例的 Linux 环境；Windows 请使用 README 的原生启动命令。

```bash
docker build -t rizhi-cs-agent:local .
docker run --rm --network host \
  -e MODEL_BASE_URL=http://127.0.0.1:8100/v1 \
  -e MODEL_NAME=qwen-base \
  -e EMBED_MODEL=/models/bge-small-zh-v1.5 \
  -e RERANK_MODEL=/models/bge-reranker-base \
  -e ADMIN_TOKEN \
  -v /srv/models:/models:ro \
  -v "$PWD/data:/app/data" \
  rizhi-cs-agent:local
```

ADMIN_TOKEN 从你自己的运行环境传入，不写在镜像、仓库或网页里。默认只监听 127.0.0.1:8111；在宿主机浏览器打开该地址。data 挂载保留模拟业务状态和经验数据。默认禁用付费外部模型调用。

## 公开部署边界

本版没有完成公网多租户认证、全站限额、BYOK 密钥隔离或互联网压力测试。不要把仅本地可用当作已经完成公网部署。本轮也没有发布到任何云网站或替你创建收费资源。

