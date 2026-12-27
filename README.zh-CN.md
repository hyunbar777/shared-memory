# Shared Memory Control Plane（多 Agent 共享记忆控制面）

[English](README.md) | [简体中文](README.zh-CN.md)

**面向多 Agent 编程工作流的轻量级、受治理共享记忆 MCP 服务——基于 FastAPI + PostgreSQL/pgvector。**

让 Cursor、Claude Code、Codex、Gemini CLI、OpenCode、Cline、Trae、Kimi、DeepSeek Harness 等客户端跨设备共用同一份可审计的长期记忆，无需部署重量级向量数据库集群。

---

## 核心特色

不同于“把聊天记录无脑塞进向量库”，本项目在单个 PostgreSQL/pgvector 实例上构建了轻量治理闭环：

- **受监督写入管线**：敏感信息拦截 → 可选 LLM 提炼 → 空间内去重 → 同空间 Top-3 语义冲突检测 → 冻结进审核队列 → 保存回执存证。
- **分层上下文视图（`context_get_view`）**：按字节预算裁剪 `user_md` 与 `memory_md`，并生成稳定 `view_revision` 哈希，利于提示词前缀缓存。
- **服务端真实回执**：通过 `read_log` 自动汇总 Agent 本轮真实读写与保存回执，不依赖客户端自报。
- **严格空间隔离**：每个 Agent 使用独立 Bearer Token（支持过期、吊销、轮换、只读模式），记忆、文档、实体、关系和技能全部按空间隔离。
- **无 Key 也可降级运行**：未配置 Embedding / LLM API 时自动退化为关键词检索，随时可通过 OpenAI 兼容接口平滑升级。
- **技能进化闭环**：原文引证校验 → 多用例双版本回测 → 管理员采用 → 一键回滚。
- **双协议入口**：Streamable HTTP MCP（`/mcp/`）+ REST RPC（`/api/rpc/{tool}`）。

---

## 快速开始（Docker Compose）

无需外部数据库，也无需先填模型 API Key 即可启动：

```bash
git clone https://github.com/hyunbar777/shared-memory.git
cd shared-memory

cp .env.example .env
# 生成强随机管理员令牌和数据库密码
openssl rand -hex 32   # 填入 MCP_AUTH_TOKEN
openssl rand -hex 24   # 填入 PGPASSWORD
chmod 600 .env

# 启动自带 PostgreSQL 16 + pgvector、自动执行迁移，并在 127.0.0.1:18080 暴露服务
docker compose up -d --build
```

验证服务：

```bash
./scripts/smoke_test.sh
```

为客户端生成独立最小权限令牌（自动打印各客户端配置片段）：

```bash
./scripts/add_agent.sh cursor --spaces shared:general
./scripts/add_agent.sh reviewer --read-only --spaces shared:general
```

> **注意**：通过反向代理挂载在子路径（如 `/memory`）下时，客户端 MCP URL **必须保留末尾斜杠**（例如 `https://your.domain.example/memory/mcp/`）。

---

## 复用已有 PostgreSQL / 反向代理

1. 修改 `.env` 中的 `PGHOST` / `PGUSER` / `PGPASSWORD` / `PGDATABASE`（或 `DATABASE_URL`）。
2. 按需调整 [docker-compose.external-db.yml](docker-compose.external-db.yml) 中的外部网络名并启动：
   ```bash
   docker compose -f docker-compose.external-db.yml up -d --build
   ```
3. Nginx / Caddy 示例见 [deploy/](deploy/)。

---

## 动态向量维度与重算

初始化数据库时，`app.migrate` 会自动将迁移中的向量列维度替换为 `.env` 里的 `EMBEDDING_DIM`（pgvector HNSW 支持 `<= 2000`，例如 BGE-M3 `1024` 或 `text-embedding-3-small` `1536`），并在维度不一致时拒绝启动以防静默损坏。

开启或更换同维度 Embedding 模型后，可执行：

```bash
docker compose exec memory-api python -m app.reembed
```

---

## 文档目录

- [自托管部署指南](docs/deployment.md)：独立部署、外部库接入、反代、备份与升级
- [架构规划书](docs/architecture.md)：三层 × 五类记忆模型、冲突裁决与重排设计
- [客户端接入手册](docs/clients.md)：Cursor / Claude Code / Codex / Gemini CLI / OpenCode / Cline / Trae / Kimi / DSH / Cherry Studio / REST 详细配置
- [Agent 全局指令模板](docs/agent-instructions.md)：各客户端全局规则放置位置与通用指令

---

## 本地开发与测试

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
ruff check app tests scripts
pytest
```

详情见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [SECURITY.md](SECURITY.md)。

## 开源协议

[MIT](LICENSE)
