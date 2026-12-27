# 多 Agent 共享上下文与记忆系统架构规划书

| 项目 | 内容 |
|---|---|
| 文档版本 | v1.0 |
| 日期 | 2026-12-26 |
| 状态 | 规划基线，待实施评审 |
| 系统代号 | Shared Memory Control Plane（SMCP） |
| 首期部署 | 单机 Docker Compose（2 核 4G 起即可） |
| 核心存储 | PostgreSQL + pgvector，单库单实例 |

---

## 1. 背景与目标

多个 Agent（DeepSeek、豆包、GLM、DeepSeek Harness、Kimi、Cursor 等）各自维护会话上下文，导致事实、偏好、决策和项目进展无法跨 Agent、跨设备复用。单纯把所有聊天记录放进一个向量库，又会带来检索噪音、上下文膨胀、冲突记忆和不可审计等问题。

本系统建设的不是“聊天记录仓库”，而是一个**共享上下文控制面与经验进化系统**：

1. 所有 Agent 读写同一份长期记忆，跨设备实时生效。
2. 每轮对话只获得当前任务需要的上下文，而不是全量历史。
3. 记忆的读取、写入、修改、冻结、遗忘均有记录、可解释、可维护。
4. 项目文档与长期事实分层管理，避免常驻上下文无限增长。
5. 从真实使用过程沉淀可复用流程，并经回测后演进为技能。
6. 数据保持开放格式和标准 PostgreSQL 存储，可备份、可导出、可整体迁移。

### 1.1 总体成功标准

- 在设备 A 的任一 Agent 中保存一条事实，设备 B 不复述即可检索到。
- 能明确查看每轮对话读取了哪些记忆、写入了哪些记忆、使用了哪些技能。
- 同一事实重复写入不会产生重复条目；冲突写入不会静默覆盖旧版本。
- 常驻记忆始终有预算上限，长期记忆按需检索，注入长度受控。
- 技能改进必须有依据、有草稿、有回测，默认人工采用。
- 服务器更换时，通过数据库导出和恢复完成迁移，客户端只需更换服务地址。

---

## 2. 已确认的范围与约束

### 2.1 建设范围

- 集中式记忆服务，对外提供 MCP 与 REST 两类入口。
- PostgreSQL + pgvector 统一保存正文、元数据、向量、版本与审计数据。
- 三层记忆：运行时记忆、项目档案、记忆空间。
- 五类内容：画像、事实、决策、情景、程序性经验。
- 每轮上下文视图（View）、视图版本与每轮回执（Turn Receipt）。
- 受监督保存、去重、冲突待裁决、后台巩固、遗忘与归档。
- 实体及其关系，辅助关联检索与溯源。
- 技能版本、复盘建议、测试用例、回测与人工采用。
- HTTPS、令牌鉴权、可写范围控制、每日备份与迁移能力。

### 2.2 部署与成本约束

- 首期采用单机 Docker Compose 部署（2 核 4G 起即可），不依赖托管数据库，也可复用既有 PostgreSQL/pgvector 实例。
- 所有数据存储在标准 PostgreSQL 中，可随时通过 `pg_dump` / 恢复完成整站迁移。
- 不采用 NAS 作为首期部署环境。
- 不为个人量级记忆采购高规格数据库或独立向量数据库。
- embedding 统一通过 API 生成，不在服务器本地运行向量模型或大语言模型。
- 所有 Agent 使用同一个 embedding 模型；模型更换必须全量重建向量。

### 2.3 非目标

- 不用 Git 定时 pull 实现多设备动态记忆同步。
- 不让多个客户端直接连接数据库。
- 不在首期建设多主数据库、分布式向量集群或多租户 SaaS。
- 不默认开启技能自动采用。
- 不保存无提炼的完整聊天流水作为长期记忆。
- 不让历史记忆覆盖用户当前指令。

---

## 3. 关键架构决策

| 编号 | 决策 | 理由 |
|---|---|---|
| ADR-01 | 采用集中式服务，各设备统一访问一个 HTTPS 地址 | 保证跨设备实时读写，避免文件同步延迟和冲突 |
| ADR-02 | PostgreSQL + pgvector 为唯一在线存储 | 正文、过滤条件、向量和审计同事务管理，消除双写不一致 |
| ADR-03 | MCP 与 REST 共用同一业务服务层 | 避免两类入口产生不同写入规则和数据语义 |
| ADR-04 | 三层记忆与五类内容正交设计 | “如何参与每轮”与“记忆是什么”分别治理 |
| ADR-05 | 运行时记忆常驻，档案与记忆空间按需读取 | 控制注入预算，减少无关记忆干扰 |
| ADR-06 | 所有写入经受监督保存管道 | 保证提炼、去重、路由、冲突检测和回执一致执行 |
| ADR-07 | 动态记忆以数据库为单一事实来源 | 防止 USER.md、MEMORY.md 与数据库双写漂移 |
| ADR-08 | 人工维护文件与正式技能走私有 Git | 保留版本记录；Git 只负责人工文件与备份，不负责实时同步 |
| ADR-09 | 每轮生成不可变 View，并记录 Turn Receipt | 上下文可复现、读写可解释、便于审计与复盘 |
| ADR-10 | 技能草稿必须回测，默认人工 Adopt | 防止自动进化把错误经验固化为技能 |
| ADR-11 | 备份与同步分离 | 集中服务负责同步；pg_dump/导出文件只负责容灾 |
| ADR-12 | 历史记忆永不高于当前指令 | 过期或错误记忆不能反过来约束用户当下要求 |

---

## 4. 总体架构

```mermaid
flowchart LR
    subgraph Clients["Agent 与客户端"]
        C1["Cursor / Kimi / Harness<br/>MCP HTTP 或 stdio 适配"]
        C2["豆包<br/>远程 HTTPS MCP"]
        C3["GLM 托管 Agent<br/>声明 MCP Server"]
        C4["DeepSeek API / 其他应用<br/>REST 或 SDK"]
        C5["纯聊天页等受限端<br/>短摘要降级"]
    end

    subgraph Edge["接入层：HTTPS 反向代理"]
        E1["TLS + 令牌/OAuth<br/>Agent 身份与限流"]
    end

    subgraph Service["共享记忆控制面"]
        S1["View Builder<br/>分层策略与预算"]
        S2["Save Pipeline<br/>提炼·去重·路由·冲突"]
        S3["Retrieval<br/>向量·过滤·实体·重排"]
        S4["Review & Consolidation<br/>待裁决·归档·巩固"]
        S5["Skill Evolution<br/>复盘·草稿·回测"]
        S6["Audit & Receipt<br/>视图版本·每轮回执"]
    end

    subgraph Data["PostgreSQL + pgvector"]
        D1[("运行时记忆 / 项目档案<br/>记忆空间 / 实体关系")]
        D2[("版本审计 / 技能进化<br/>视图与回执")]
    end

    Git["私有 Git<br/>USER.md / AGENTS.md<br/>正式 SKILL.md / 导出备份"]
    Backup["每日 pg_dump<br/>本地保留 + 异地副本"]

    C1 & C2 & C3 & C4 --> E1
    E1 --> S1 & S2 & S3
    S1 --> S6
    S2 --> S4
    S3 --> D1
    S1 --> D1
    S2 --> D1
    S4 --> D1 & D2
    S5 --> D2
    S6 --> D2
    D1 & D2 --> Backup
    Service -.单向导出/人工维护.-> Git
```

### 4.1 组件职责

| 组件 | 职责 | 不负责 |
|---|---|---|
| View Builder | 组装本轮常驻上下文、可检索来源、预算和可写范围 | 不直接修改记忆 |
| Save Pipeline | 提炼候选内容，决定写入层级与空间，处理冲突 | 不绕过审核直接覆盖冲突记忆 |
| Retrieval | 召回、过滤、实体扩展、重排、读取文档片段 | 不把所有命中结果全文注入 |
| Review & Consolidation | 处理待裁决项、归档、合并、过期降权 | 不在无审计情况下物理删除历史 |
| Skill Evolution | 从会话与回执产生技能建议、草稿和回测 | 不默认自动采用草稿 |
| Audit & Receipt | 保存视图版本、每轮读写和技能使用记录 | 不记录未脱敏的密钥与凭据 |

---

## 5. 记忆模型：三层 × 五类

### 5.1 三层记忆

| 层 | 内容 | 参与方式 | 默认预算与治理 |
|---|---|---|---|
| L0 运行时记忆 | 画像、稳定偏好、当前项目约定、下一轮必用事实 | 每轮常驻，渲染为紧凑 USER.md 与 MEMORY.md | USER.md 建议 4KB、MEMORY.md 建议 10KB；条目分 Low/Normal/Critical；超预算按主题归档至 L2 |
| L1 项目档案 | 设计、调查、排障过程、交接、长决策说明 | 先检索摘要与分段，相关时再读全文 | 文档版本化；支持归档；禁止命中后自动注入全文 |
| L2 记忆空间 | 长期事实、决策、情景、证据、实体关系 | 按项目/主题划分空间，按需召回 | 向量召回与重排；支持共享范围、冻结、遗忘和导出 |

三层是**参与方式**，不是三套数据库。统一通过 `tier`、空间与状态字段区分。

### 5.2 五类内容

| 类型 | 定义 | 典型层级 |
|---|---|---|
| profile | 身份、稳定偏好、表达与工作习惯 | L0，长期证据可归档至 L2 |
| fact | 客观事实、环境配置、项目状态 | L0 或 L2 |
| decision | 决策、理由、取舍与时间 | L2；长说明关联 L1 |
| episode | 一次任务或会话的提炼摘要 | L2，可进一步提炼为 fact/decision/procedure |
| procedure | 被验证或被纠正过的可复用做法 | L0/L2；成熟后可成为技能草稿输入 |

### 5.3 记忆空间

- 空间按项目或主题命名，例如 `project:xxx`、`topic:xxx`。
- 空间是长期证据的逻辑边界，不是独立数据库。
- 每个 Agent 由令牌绑定身份，并被授予可检索空间集合与可写空间子集。
- 跨空间检索必须显式授权；默认只在当前项目空间与共享空间内检索。

### 5.4 Git 与数据库的单一事实来源

| 内容 | 唯一事实来源 | 同步方向 |
|---|---|---|
| 稳定身份、项目约定、人工维护的 AGENTS.md | 私有 Git | 换机 clone/pull |
| 动态偏好、事实、决策、待办、情景 | 记忆库 | Agent 实时读写 |
| MEMORY.md 人工摘要 | 若由库生成，则以库为准 | 数据库 → 文件单向导出，禁止手工改回后覆盖库 |
| 正式采用的 SKILL.md | 私有 Git | 人工提交与版本管理 |
| 技能建议、草稿、用例、回测、使用统计 | 记忆库 | 仅库内管理 |

原则：**Git 可保存快照和备份，但不承担动态记忆的多端同步。**

---

## 6. 每轮上下文视图与策略

### 6.1 默认分层策略

每轮开始，客户端调用 `context.get_view`，服务生成一个不可变 View：

1. 固定放入 L0 的 USER.md 与 MEMORY.md。
2. 声明本轮可检索的 L1 文档集合与 L2 空间。
3. 返回可用检索、保存和文档读取工具。
4. 返回本轮注入预算、可写范围与 `view_revision`。
5. 本轮内 View 不变；下一轮仅在相关内容变化时生成新 revision。

示例：

```json
{
  "view_revision": 184,
  "runtime": {
    "user_md": "...",
    "memory_md": "...",
    "revision": 37
  },
  "searchable": {
    "document_sets": ["project:shared-memory"],
    "memory_spaces": ["project:shared-memory", "shared:preferences"]
  },
  "writable": {
    "memory_spaces": ["project:shared-memory"],
    "runtime": ["working_memory"]
  },
  "budget": {
    "runtime_max_tokens": 1800,
    "recall_max_tokens": 1500,
    "document_read_max_tokens": 4000
  }
}
```

### 6.2 后续可选策略与增强

| 策略/增强 | 作用 | 首期状态 |
|---|---|---|
| 分层策略 | L0 常驻，L1/L2 按需 | 默认启用 |
| 通用策略 | 所有来源共享一个预算，由模型选择使用 | 后续可选 |
| 主动记录 | 回合内提示模型识别值得保存的事实 | P2 后可选 |
| 轻量上下文 | 进一步压低常驻上下文总量 | 可选 |
| 作用域组合 | 指定来源顺序和可写子集 | 通过空间权限实现基础版 |

### 6.3 提示词前缀稳定

- L0 内容未变化时，保持原快照与原 revision，不重新排版。
- 检索仅更新访问时间时，不重排已注入内容。
- View 中稳定内容置前，本轮动态内容置后，提高前缀缓存复用率。

### 6.4 每轮回执

客户端在轮次结束回传 `turn_receipt`：

```json
{
  "view_revision": 184,
  "agent": "cursor",
  "session_id": "...",
  "reads": {"memories": [12, 18], "documents": [7]},
  "writes": {"memories": [25], "pending": [3]},
  "skills_used": ["release-notes"],
  "save_receipts": ["sr_20261226_001"]
}
```

回执用于解释“本轮为什么知道这些、写到了哪里”，也是技能复盘的重要输入。

---

## 7. 写入、冲突与巩固

### 7.1 受监督保存管道

```mermaid
flowchart LR
    A["候选内容<br/>手动保存/自动识别/会话复盘"] --> B["敏感信息检查"]
    B --> C["提炼为事实/决策/程序"]
    C --> D["哈希去重 + 语义近似检测"]
    D --> E["路由<br/>L0 / L1 / L2 与目标空间"]
    E --> F{"冲突或低置信？"}
    F -- 否 --> G["写入并生成新 revision"]
    F -- 是 --> H["pending/frozen<br/>进入人工裁决"]
    G --> I["保存回执：去向与原因"]
    H --> I
```

### 7.2 写入规则

- 明确说“记住”的内容仍须提炼，不直接保存整段原文。
- `content_hash` 负责完全重复去重；向量近似负责提示潜在重复与冲突。
- 冲突时新旧措辞均保留，新版本进入 `pending` 或 `frozen`，不得静默覆盖。
- 涉及凭据、生产环境、不可逆操作的记忆默认人工确认。
- L0 超预算时，优先归档 Low，再归档 Normal；Critical 仅在人工确认后降级或归档。
- 更新正文与向量必须在同一数据库事务内完成。
- 遗忘采用软删除，审计记录保留；物理清理由受控维护任务执行。

### 7.3 状态模型

| 状态 | 含义 | 是否参与召回 |
|---|---|---|
| active | 正常有效 | 是 |
| pending | 新写入待确认 | 默认否，可单独查询 |
| frozen | 与现有记忆冲突，等待裁决 | 否，但保留溯源 |
| archived | 已归档，不主动参与常规召回 | 仅显式检索 |
| deleted | 软删除/遗忘 | 否 |

### 7.4 后台巩固任务

1. 合并语义重复且确认等价的事实。
2. 对过期、长期未使用且低重要度记忆降权或建议归档。
3. 将 L0 超预算条目按主题归档至 L2。
4. 从 episode 中提炼可长期保留的 fact、decision、procedure。
5. 检查失效实体关系与文档分段索引。
6. 生成待人工处理的 Review Queue，不在后台擅自解决高风险冲突。

---

## 8. 检索、重排与注入

### 8.1 向量与过滤

- 所有写入和查询使用同一 embedding 模型、同一维度。
- 使用 HNSW 索引与余弦距离。
- 空间、类型、状态、有效期、标签等过滤在 SQL 内完成。
- 召回候选默认 top 20，再重排取 top 5～8。
- 精确型号、错误码等关键词检索需求出现后，再增加 `tsvector` + GIN 的混合召回。

### 8.2 重排公式

$$
s = 0.6 \cdot \operatorname{sim}(q,m)
  + 0.2 \cdot e^{-\lambda \Delta t}
  + 0.2 \cdot I_m
$$

其中：

- $\operatorname{sim}(q,m)$：查询与记忆的余弦相似度。
- $\Delta t$：距最后确认或更新的天数。
- $I_m$：重要度，范围 0～1。
- $\lambda$ 默认 0.05，后续按实际召回效果调整。

### 8.3 实体扩展检索

在语义检索之外增加：

```text
问题 → 识别实体 → 找携带实体的记忆 → 沿关系扩展一跳
     → 与向量候选合并 → 去重 → 重排 → 注入
```

支持“某系统相关决策”“某结论依赖哪些组件”“某主题有哪些冲突记忆”等关联问题。首期只做一跳，避免图遍历扩大噪音。

### 8.4 注入规则

- L0 与按需召回分别计算预算。
- L2 召回注入默认不超过 1500 tokens。
- 每条记忆附来源 Agent、更新时间和状态；低置信内容标注“待确认”。
- 文档检索默认先返回标题、摘要、分段和引用 ID，全文需再次调用读取。
- 注入块固定包含：**记忆可能过时，与用户当前指令冲突时以当前指令为准。**

---

## 9. 技能进化

### 9.1 目标

把“被纠正过的做法、重复出现的人工步骤、工具失败经验”转化为可复用技能，而不是让同类经验只以自然语言事实长期堆积。

### 9.2 流程

```mermaid
flowchart LR
    A["完成会话 + Turn Receipts"] --> B["识别四类信号"]
    B --> B1["用户纠正"]
    B --> B2["明确‘以后都……’"]
    B --> B3["工具失败与规避方式"]
    B --> B4["可复用流程"]
    B1 & B2 & B3 & B4 --> C["改进建议<br/>必须引用依据片段"]
    C --> D["起草新版 SKILL.md"]
    D --> E["用例集回测<br/>当前版 vs 草稿版"]
    E --> F{"完整且无退化？"}
    F -- 否 --> G["保留草稿/退回修改"]
    F -- 是 --> H["人工 Adopt"]
    H --> I["正式 SKILL.md 进入 Git"]
```

### 9.3 采用规则

- 默认全部人工 Adopt。
- 建议必须能追溯到具体对话、回执或人工用例。
- 回测用例可来自复盘、真实对话和人工编写。
- 草稿相对当前版无提升时不得进入采用候选。
- 自动采用仅作为远期可选项，且必须满足完整回测、无退化、可回滚。
- 复盘数据须脱敏；密钥、令牌、个人敏感信息不得写入技能或测试用例。

---

## 10. 数据模型规划

### 10.1 核心表

| 表 | 用途 |
|---|---|
| memories | L0/L2 的记忆正文、类型、空间、优先级、状态、向量 |
| memory_spaces | 项目/主题空间与共享属性 |
| documents / document_chunks | L1 项目档案、版本及分段向量 |
| entities / memory_entities | 实体、记忆与实体关系 |
| memory_revisions | 记忆编辑、状态变化、遗忘的审计版本 |
| turn_receipts | 每轮 View、读写、技能使用与保存回执 |
| review_items | 冲突、低置信、归档与技能建议的统一待裁决队列 |
| skills / skill_versions | 技能元数据与版本 |
| skill_cases / skill_backtests | 技能测试用例与回测结果 |
| view_revisions | 每轮视图版本及组成摘要 |

### 10.2 核心 DDL 示例

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE memory_spaces (
  id         BIGSERIAL PRIMARY KEY,
  name       TEXT UNIQUE NOT NULL,
  kind       TEXT DEFAULT 'project',
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE memories (
  id           BIGSERIAL PRIMARY KEY,
  tier         TEXT NOT NULL DEFAULT 'space',  -- runtime / space
  type         TEXT NOT NULL,                  -- profile/fact/decision/episode/procedure
  space_id     BIGINT REFERENCES memory_spaces(id),
  summary      TEXT NOT NULL,
  detail       TEXT,
  content_hash TEXT NOT NULL UNIQUE,
  tags         JSONB DEFAULT '[]',
  source_agent TEXT NOT NULL,
  priority     TEXT DEFAULT 'normal',          -- low/normal/critical
  status       TEXT DEFAULT 'active',          -- active/pending/frozen/archived/deleted
  importance   REAL DEFAULT 0.5,
  confidence   REAL DEFAULT 1.0,
  revision     BIGINT DEFAULT 1,
  embedding    vector(1024),                   -- 按最终模型维度调整
  expires_at   TIMESTAMPTZ,
  created_at   TIMESTAMPTZ DEFAULT now(),
  updated_at   TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX memories_embedding_hnsw
  ON memories USING hnsw (embedding vector_cosine_ops)
  WHERE status = 'active';

CREATE INDEX memories_tags_gin ON memories USING gin (tags);
CREATE INDEX memories_filter_idx
  ON memories (tier, type, space_id, status);
```

### 10.3 一致性要求

- 正文、状态、向量与版本号同事务更新。
- 重复保存依赖 `content_hash` 唯一约束保证幂等。
- 所有人工编辑生成新 revision，不原地抹除历史。
- 文档分段向量与文档版本绑定，文档更新后旧版本保留但退出默认召回。
- 数据导出包含空间、记忆、文档、实体、版本和技能进化数据，避免只导出向量而失去语义。

---

## 11. 接口与客户端接入

### 11.1 接口原则

- MCP 工具与 REST 端点一一对应，共用业务逻辑。
- 所有写操作返回保存回执。
- 所有检索结果返回可引用的记忆或文档 ID。
- 所有接口校验 Agent 身份、空间范围与操作权限。

### 11.2 分阶段工具集

| 阶段 | 工具 |
|---|---|
| P0 | `memory_add`（临时最小版）、`memory_search`、`memory_get_profile` |
| P1 | `context.get_view`、`doc_search`、`doc_read`、`turn_receipt` |
| P2 | `memory_save`、`review_list`、`review_resolve`、`memory_update`、`memory_forget`、`runtime_archive` |
| P3 | `entity_explore`、`memory_ask`（回答附记忆引用） |
| P4 | `skill_suggest`、`skill_backtest`、`skill_adopt`、`skill_list` |

P1 完成后，`memory_add` 退出正式使用，统一由 `memory_save` 替代。

### 11.3 客户端接入矩阵

| 客户端 | 接入方式 | 备注 |
|---|---|---|
| Cursor | MCP | 优先统一连接远程 HTTPS 服务 |
| Kimi Code CLI | MCP stdio 或 HTTP | 通过 `kimi mcp add` 配置 |
| 豆包 | 远程 HTTPS MCP | 必须公网 HTTPS，启用 OAuth 或静态鉴权 |
| GLM / 智谱托管 Agent | 声明 MCP Server 名称与 URL | 按其权限策略配置工具调用确认 |
| DeepSeek Harness | 取决于 Harness 的 MCP 客户端能力 | 支持则接 MCP，否则走 REST |
| DeepSeek API / 其他不支持 MCP 的应用 | REST/SDK | 构造 prompt 前读取，会话结束后保存 |
| 手机或纯聊天页等受限端 | 短摘要降级 | 不承诺自动读写完整记忆 |

---

## 12. 安全与权限

1. 公网仅暴露 HTTPS MCP/REST 服务；PostgreSQL 端口不开放公网，原则上也不对局域网开放。
2. 令牌只保存哈希；每个 Agent 使用独立令牌，禁止共享身份。
3. 令牌绑定可检索空间、可写空间和允许操作；只读 Agent 不得触发写入复盘。
4. 写操作记录来源 Agent、会话、视图版本和保存回执。
5. 对检索、保存、文档读取分别设置速率限制与大小限制。
6. 凭据、密钥、令牌默认不进入长期记忆；命中敏感信息模式时拒绝或要求人工确认。
7. 备份文件包含私密记忆，需加密或至少限制访问；异地副本同等保护。
8. 第三方模型 API 仅接收提炼或 embedding 所需最小内容，不发送整库数据。
9. 审计日志不记录明文敏感内容。
10. 所有技能草稿与外部安装技能均视为不可信输入，采用前审查。

---

## 13. 备份、运维与迁移

### 13.1 备份

- 每日执行 `pg_dump`，压缩并附日期。
- 本地保留最近 30 份，定期保留月度快照。
- 至少一份副本同步到该服务器之外。
- 每季度至少进行一次恢复演练，验证备份不是“只存在但不可用”。
- Git 中的人工文件和正式技能按 Git 自身机制容灾，不替代数据库备份。

示例：

```bash
pg_dump "$DATABASE_URL" | gzip > "backups/memory-$(date +%F).sql.gz"
```

### 13.2 运行监控

首期只监控必要指标：

- 服务可用性、HTTPS 证书有效期、磁盘容量。
- PostgreSQL 连接数、慢查询、数据库体积。
- 每轮注入 token 数、检索延迟、保存失败数。
- pending/frozen 数量、L0 使用率、归档数量。
- 备份是否成功、异地副本是否更新。
- 技能建议数、回测通过率、人工采用率。

### 13.3 服务器迁移 Runbook

1. 新环境安装同大版本 PostgreSQL 与 pgvector。
2. 暂停写入或进入短时维护窗口。
3. 执行最终 `pg_dump` 并校验文件完整性。
4. 新环境恢复数据库，运行表计数、关键记忆抽查和向量检索验证。
5. 启动同一版本服务，执行读写与权限回归测试。
6. 切换 HTTPS 域名解析；客户端优先只改域名，不改配置结构。
7. 全客户端完成一次跨设备验收。
8. 保留旧环境只读观察一段时间，确认无误后释放。
9. 更新备份任务与异地副本目标。

---

## 14. 分阶段实施计划与验收

| 阶段 | 建设内容 | 验收标准 |
|---|---|---|
| P0 最小闭环 | PostgreSQL/pgvector、核心 DDL、最小 MCP/REST、HTTPS 与令牌、每日备份 | 能写入并检索；重复内容不重复入库；数据库不公网暴露；备份可恢复 |
| P1 三层与视图 | L0/L1/L2、项目文档、View Builder、revision、Turn Receipt、前缀稳定 | L0 不超预算；每轮可查看读写清单；档案命中后按需读全文 |
| P2 保存治理 | 统一 `memory_save`、提炼路由、冲突 pending/frozen、Review Queue、L0 归档 | 冲突不静默覆盖；保存回执说明去向；只读 Agent 无法写入 |
| P3 巩固与实体 | 后台合并降权、episode 提炼、实体与一跳扩展、带引用问答 | 重复与过期记忆减少；能按实体追溯相关事实和决策 |
| P4 技能进化 | 技能版本、复盘建议、用例、回测、人工 Adopt、Git 导出 | 建议有依据；草稿有回测；无提升不能采用；采用后可回滚 |
| 迁移专项 | 新环境恢复、域名切换、全客户端回归 | 不丢记忆、不丢版本、检索正常、客户端仅改地址 |

### 14.1 实施原则

- P0/P1 先形成可用产品，不等所有高级能力完成再上线。
- 高级能力通过新增表和服务模块扩展，不改变客户端基本接入方式。
- 每阶段完成后用真实跨 Agent、跨设备任务验收，而不是只测 API。
- 如果某阶段收益不明确，保持系统在当前阶段运行，不为“完整”而堆功能。

---

## 15. 主要风险与应对

| 风险 | 表现 | 应对 |
|---|---|---|
| 集中服务单点 | 服务器或网络不可用时所有端无法查记忆 | 自动重启、健康检查、每日备份；必要时提供只读最近快照 |
| 记忆污染 | 错误、重复、过期事实被反复注入 | 受监督保存、状态机、重排、Review Queue、当前指令优先 |
| 上下文膨胀 | L0 越来越长，档案全文被频繁注入 | 分层预算、归档、先检索后读取、注入硬上限 |
| 跨 Agent 误写 | 一个 Agent 修改不应修改的空间 | 独立令牌、可写空间白名单、审计与回滚 |
| embedding 更换 | 旧向量与新查询不可比 | 模型配置固定；更换时停写并全量重建 |
| 技能错误进化 | 把偶然对话或错误纠正固化为规则 | 建议引用依据、回测、默认人工采用、可回滚 |
| 备份泄露 | 导出文件包含私密记忆 | 加密、访问控制、异地副本同等保护 |
| 过度工程 | 图谱和进化功能拖慢最小闭环 | 严格按 P0～P4 分阶段，保留随时停止扩展的能力 |

---

## 16. 默认参数基线

| 参数 | 默认值 | 调整条件 |
|---|---|---|
| USER.md 预算 | 4KB | 常驻画像不足时先提炼，不直接加预算 |
| MEMORY.md 预算 | 10KB | 超预算优先归档 |
| L2 召回候选 | 20 | 召回不足时适当增加 |
| 最终注入记忆 | 5～8 条 | 按任务复杂度调整 |
| L2 注入上限 | 1500 tokens | 原则上不提高 |
| 文档单次读取上限 | 4000 tokens | 长文档分段读取 |
| 重排权重 | 相似度 0.6 / 时间 0.2 / 重要度 0.2 | 用真实任务评估后调整 |
| 时间衰减 $\lambda$ | 0.05/天 | 过期干扰明显时增大 |
| 实体扩展 | 一跳 | 默认不做多跳 |
| 本地备份 | 每日，保留 30 份 | 另保留月度快照 |
| 技能采用 | 人工 Adopt | 不默认自动化 |

---

## 17. 参考资料

- dsh-mnemon 概览与三层记忆、分层策略：<https://mnemon.dev/zh/docs/dsh-mnemon/>
- dsh-mnemon 项目说明：每轮回执、受监督保存、Sources/Strategy/Core/View、技能复盘与回测：<https://www.dshplugin.store/plugin/omdsh-dev/dsh-mnemon>
- Kimi Code CLI MCP 配置：<https://moonshotai.github.io/kimi-cli/zh/customization/mcp.html>
- 豆包远程 MCP Server 接入说明：<https://open.doubao.com/document/plugin-docs-center/02-mcp/01-mcp-server/introduction-and-use-cases>
- 智谱托管 Agent 连接 MCP：<https://docs.bigmodel.cn/cn/managed-agents/mcp>

---

## 18. 规划结论

本规划以“**一个集中服务、一个 PostgreSQL/pgvector 数据库、一个统一 HTTPS 入口**”为底座，以“**三层记忆、每轮 View、受监督保存、可见回执**”为核心，以“**实体关联与技能回测进化**”为后续增强。

首期不追求功能数量，优先跑通 P0/P1 的真实跨 Agent、跨设备闭环。后续能力均在该底座上增量扩展，且所有数据可通过标准 PostgreSQL 导出，随时完成低风险迁移。
