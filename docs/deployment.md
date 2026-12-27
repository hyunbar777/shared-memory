# Self-Hosting & Deployment Guide（自托管部署指南）

本指南介绍如何在一台干净的 Linux/macOS 主机上快速部署 Shared Memory Control Plane，以及如何在已有 PostgreSQL/pgvector 和反向代理的环境中接入。

---

## 1. 环境要求

- Docker 与 Docker Compose v2
- （可选）OpenAI 兼容的 Embedding API（推荐，用于语义检索；不配置时自动降级为关键词检索）
- （可选）OpenAI 兼容的 Chat Completions API（用于 LLM 提炼、冲突判定、`memory_ask` 与技能回测；不配置时对应能力优雅降级）
- （公网部署推荐）域名 + HTTPS 反向代理（Nginx / Caddy / Traefik）

---

## 2. 方式一：一键独立部署（推荐）

内置 `pgvector/pgvector:pg16` 数据库与 `memory-api` 服务，启动时**自动执行数据库迁移**（并按 `EMBEDDING_DIM` 动态建列）。

```bash
cp .env.example .env
# 1. 生成强随机管理员令牌与数据库密码
openssl rand -hex 32   # 填入 MCP_AUTH_TOKEN
openssl rand -hex 24   # 填入 PGPASSWORD

# 2. 按需编辑 .env（至少设置 MCP_AUTH_TOKEN、PGPASSWORD；如用 OpenAI 兼容模型再填 EMBEDDING_* / LLM_*）
chmod 600 .env

# 3. 启动（自动构建、初始化 pgvector、运行 migrations/）
docker compose up -d --build
```

验证服务状态：

```bash
# 存活探针（免鉴权）
curl -fsS http://127.0.0.1:18080/live

# 健康与模型配置状态（需管理员令牌）
TOKEN=$(grep '^MCP_AUTH_TOKEN=' .env | cut -d= -f2-)
curl -fsS -H "Authorization: Bearer $TOKEN" http://127.0.0.1:18080/health
```

> 默认仅绑定 `127.0.0.1:18080`，不会直接把数据库或 API 暴露到公网。

---

## 3. 方式二：复用已有 PostgreSQL/pgvector 与反代

如果服务器已有 `pgvector` 实例和 Nginx/Caddy 网络：

1. 在既有数据库中创建独立库（不要与其它业务表混用）：
   ```sql
   CREATE DATABASE shared_memory;
   ```
2. 在 `.env` 中填入既有数据库的 `PGHOST`、`PGPORT`、`PGUSER`、`PGPASSWORD`、`PGDATABASE`（或直接设置 `DATABASE_URL`）。
3. 复制并调整 `docker-compose.external-db.yml` 中的外部网络名，然后启动：
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.external-db.yml up -d --build
   ```

> **提示**：服务启动时仍会自动运行 `app.migrate` 执行尚未应用的迁移，无需手动逐个执行 SQL 文件。

---

## 4. 配置 HTTPS 反向代理

### Nginx（子路径 `/memory/` 示例）

参考 [deploy/nginx-memory.location.conf](../deploy/nginx-memory.location.conf)，插入既有 HTTPS `server` 块：

- `.env` 中设置 `PUBLIC_BASE_URL=https://your.domain.example` 与 `PUBLIC_PATH_PREFIX=/memory`。
- **客户端配置的 MCP URL 必须保留末尾 `/`**：`https://your.domain.example/memory/mcp/`，避免重定向丢失子路径前缀。
- 记得执行 `nginx -t && nginx -s reload`。

### Caddy（独立域名或子路径）

参考 [deploy/Caddyfile.example](../deploy/Caddyfile.example)。若使用独立域名（无子路径），`.env` 中将 `PUBLIC_PATH_PREFIX` 留空，此时 MCP 地址为 `https://memory.your.domain.example/mcp/`。

### 安全提醒

- 服务端根据 `PUBLIC_BASE_URL` 自动校验 MCP 请求的 `Host` / `Origin`，**不要关闭 DNS Rebinding 防护**。
- 生产环境建议在反向代理层增加请求限流（如 Nginx `limit_req`）。
- 强烈建议不要把 PostgreSQL `5432` 端口直接暴露到公网；本地排查请使用 SSH 隧道：`ssh -L 5432:127.0.0.1:5432 user@server`。

---

## 5. 日常管理：空间、令牌与备份

### 5.1 管理记忆空间与 Agent 令牌

为每个 Agent 创建独立令牌并遵守最小权限原则（`allowed_spaces` 默认仅 `["shared:general"]`）：

```bash
# 列出空间 / 新建项目空间
TOKEN=$(grep '^MCP_AUTH_TOKEN=' .env | cut -d= -f2-)
curl -fsS -X POST http://127.0.0.1:18080/api/rpc/space_create \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"project:demo","kind":"project"}'

# 生成某个客户端的独立令牌并打印各客户端配置片段
./scripts/add_agent.sh cursor --spaces shared:general,project:demo

# 创建只读令牌
./scripts/add_agent.sh reviewer --read-only --spaces shared:general
```

令牌生命周期管理均已支持 REST RPC（仅管理员可调用）：
- `token_list`：查看已有令牌元数据（不返回明文）
- `token_revoke`：按 `agent` 吊销令牌
- `token_rotate`：轮换令牌（旧令牌立即失效，返回新令牌）

详细客户端配置见 [docs/clients.md](clients.md)，Agent 使用约定见 [docs/agent-instructions.md](agent-instructions.md)。

### 5.2 备份与恢复演练

脚本自动读取 `.env` 与当前项目目录（不再写死路径或容器名）：

```bash
# 备份（默认保存到 ./backups，保留最近 30 份）
./scripts/backup.sh

# 恢复到临时库并校验表与向量扩展
./scripts/restore_test.sh backups/shared-memory-YYYYMMDD-HHMMSS.sql.gz
```

建议配置 `cron` 每日定时备份，并将备份异地同步到对象存储或其它主机：

```cron
17 3 * * * cd /path/to/shared-memory && ./scripts/backup.sh >> ./backups/backup.log 2>&1
```

### 5.3 更换 Embedding 模型 / 维度

1. 如果**向量维度不变**，更新 `.env` 的 `EMBEDDING_MODEL` 并重建向量：
   ```bash
   docker compose exec memory-api python -m app.reembed
   ```
2. 如果**向量维度变化**，先备份数据库，调整 `.env` 的 `EMBEDDING_DIM`，在迁移/调整 `memories.embedding` 与 `document_chunks.embedding` 列维度后运行 `python -m app.reembed` 并重建 HNSW 索引。

---

## 6. 升级与迁移

### 常规升级

```bash
git pull
docker compose up -d --build
```

启动时 `app.migrate` 会通过 `schema_migrations` 表自动幂等应用新增迁移。

### 跨服务器迁移

1. 新服务器安装 Docker / Compose 并准备 `.env`（保持 `MCP_AUTH_TOKEN`、`EMBEDDING_DIM` 等配置一致）。
2. 旧服务器停写并执行 `./scripts/backup.sh`。
3. 将备份文件传到新服务器，启动 Postgres 后导入：
   ```bash
   gunzip -c shared-memory-*.sql.gz | docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDATABASE"
   ```
4. 启动 `memory-api`，执行 `./scripts/smoke_test.sh` 验证。
5. 切换域名 DNS；若域名不变，各客户端配置无需修改。

---

## 7. 验收与排查

- **最小冒烟测试**：`./scripts/smoke_test.sh`
- **MCP 协议冒烟**：`docker compose exec memory-api python -m app.mcp_smoke`
- **完整验收（会写入测试数据，仅在测试环境运行）**：`python3 scripts/full_acceptance.py`
- **常见错误**：
  - 启动退出提示 `MCP_AUTH_TOKEN must be set`：检查 `.env` 是否仍为空或占位值 `REPLACE_WITH_RANDOM_TOKEN`。
  - Embedding 维度不匹配：确保 `EMBEDDING_DIM` 与所选模型输出维度一致（如 OpenAI `text-embedding-3-small` 为 `1536`，BGE-M3 为 `1024`）。
  - MCP 返回 `400 Invalid Host`：确认 `.env` 的 `PUBLIC_BASE_URL` 与实际访问域名一致。
  - `/memory/mcp` 连接失败或 307 重定向：在 URL 末尾加上 `/`（`/memory/mcp/`）。
