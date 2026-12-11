# 掌柜问数 · NL2SQL 智能问数系统

> 用自然语言直接问数据仓库：**LangGraph** 编排的 NL2SQL Agent，基于「MySQL 元数据 + Qdrant 向量召回 + Elasticsearch 全文召回」构建元数据知识库，自动生成并执行 SQL，流式返回分析结果。

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.134-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1.0-1C3C3C)
![Qdrant](https://img.shields.io/badge/Qdrant-1.16-DC244C)
![Elasticsearch](https://img.shields.io/badge/Elasticsearch-8.19-005571?logo=elasticsearch&logoColor=white)
![CI](https://github.com/0721master-yhs/data-agent/actions/workflows/ci.yml/badge.svg)
![License](https://img.shields.io/badge/License-MIT-yellow)

**🌐 在线体验**：[Demo](https://0721master-yhs.github.io/data-agent/demo/) ｜ **📚 文档**：[架构设计](docs/architecture.md) · [API 参考](docs/api.md) · [部署运维](docs/deployment.md) ｜ **📖 文档站**：<https://0721master-yhs.github.io/data-agent/>

---

## 目录

- [界面预览](#界面预览)
- [项目简介](#项目简介)
- [功能特性](#功能特性)
- [系统架构](#系统架构)
- [元数据知识库](#元数据知识库)
- [问数智能体](#问数智能体)
- [接口说明](#接口说明)
- [目录结构](#目录结构)
- [快速开始](#快速开始)
- [配置说明](#配置说明)
- [常见问题](#常见问题)
- [Roadmap](#roadmap)
- [相关文档](#相关文档)

---

## 界面预览

内置单页问数界面（`web/index.html`，由 `GET /` 返回）：左侧实时展示 Agent 每个节点的执行状态，右侧渲染 SQL 执行结果表格，全部基于 `POST /api/query` 的 SSE 事件驱动。

![掌柜问数 · 问数界面](docs/images/query-preview.png)

启动服务后浏览器打开 <http://127.0.0.1:8000/> 即可使用。

---

## 项目简介

**掌柜问数**面向数据仓库场景，让业务人员用一句自然语言就能取数：系统理解问题 → 从元数据知识库召回相关的表、字段、指标与字段取值 → 组装上下文交给大模型生成 SQL → 校验（必要时自动纠错）→ 在数仓中执行 → 流出结果。

核心难点不是「让大模型写 SQL」，而是**让它只写对的 SQL**：真实数仓有几十上百张表、字段命名晦涩、指标口径复杂。因此项目把元数据做成可检索的知识库，用**多路召回 + 过滤**把候选表字段压缩到很小范围，再让模型在受控上下文里生成 SQL，并用校验节点兜底。

核心价值：

| 能力 | 说明 |
| --- | --- |
| 🗣 自然语言问数 | 无需掌握 SQL，对话式获取数据洞察 |
| 🧱 元数据知识库 | 表/字段/指标/取值四类元数据统一建模与同步 |
| 🔍 三路召回 | 字段语义召回（Qdrant）、指标语义召回（Qdrant）、取值全文召回（ES） |
| 🎯 受控生成 | 只把召回并过滤后的表字段交给 LLM，降低幻觉与全表扫描风险 |
| 🛠 SQL 校验与自纠错 | 规划→校验→纠错→执行闭环 |
| 📡 流式反馈 | SSE 实时推送每个节点进度与最终结果 |

---

## 功能特性

- **元数据自动构建**：一份 `conf/meta_config.yaml` 描述表、字段、别名、指标，一条命令同步到 MySQL / Qdrant / ES
- **并行召回**：字段、取值、指标三路召回由 LangGraph 并发扇出，再合并去重
- **双重过滤**：`filter_table` 与 `filter_metric` 并行裁剪候选范围，避免无关表进入 Prompt
- **上下文增强**：自动注入当前日期、星期、季度与数据库方言/版本，解决「本月」「同比」这类相对时间问题
- **依赖全容器化**：MySQL、Elasticsearch（含 IK 分词）、Kibana、Qdrant、Embedding 服务一个 `docker compose up` 拉起
- **SSE 流式接口**：`POST /api/query` 直接返回 `text/event-stream`

---

## 系统架构

```mermaid
flowchart TB
    U["客户端<br/>curl / 前端"] -->|"POST /api/query"| API["FastAPI<br/>main.py"]
    API --> SVC["QueryService<br/>SSE 流"]

    SVC --> G

    subgraph G["LangGraph Agent（12 节点）"]
        direction LR
        K["extract_keywords"] --> C1["recall_column"]
        K --> C2["recall_value"]
        K --> C3["recall_metric"]
        C1 --> M["merge_retrieved_info"]
        C2 --> M
        C3 --> M
        M --> F1["filter_table"]
        M --> F2["filter_metric"]
        F1 --> X["add_extra_context"]
        F2 --> X
        X --> GEN["generate_sql"]
        GEN --> VAL["validate_sql"]
        VAL -->|无错误| RUN["run_sql"]
        VAL -->|有错误| FIX["correct_sql"]
        FIX --> RUN
    end

    G --> STORE

    subgraph STORE["存储与检索层"]
        META[("MySQL · meta<br/>表/字段/指标")]
        DW[("MySQL · dw<br/>业务数据")]
        QD[("Qdrant<br/>字段/指标向量")]
        ES[("Elasticsearch<br/>字段取值全文")]
    end

    G --> LLM["LLM<br/>OpenAI 兼容接口"]
    G --> EMB["Embedding 服务<br/>TEI · bge-large-zh-v1.5"]
```

### 技术选型

| 类别 | 技术 | 说明 |
| --- | --- | --- |
| 后端框架 | FastAPI + Uvicorn | 异步、原生 SSE |
| Agent 编排 | LangGraph（StateGraph） | 状态图 + 并行分支 + 条件路由 |
| 大模型 | OpenAI 兼容接口（默认 DeepSeek） | `conf/app_config.yaml` 中可换任意兼容服务 |
| 向量模型 | bge-large-zh-v1.5（1024 维） | 通过 TEI（text-embeddings-inference）容器提供 |
| 向量库 | Qdrant | 字段与指标的语义召回 |
| 全文检索 | Elasticsearch 8.19 + IK 分词 | 字段取值（维度值）召回 |
| 元数据 / 数仓 | MySQL 8.0 | `meta` 库存元数据，`dw` 库存业务数据 |
| ORM | SQLAlchemy 2.0（asyncmy） | 异步访问 MySQL |
| 配置 | OmegaConf + YAML 数据类 | 强类型配置对象 |

---

## 元数据知识库

元数据知识库是这套系统的「语义底座」，决定了模型能不能找到正确的表和字段。

### 1. 元数据库（MySQL `meta`）

| 表 | 作用 | 关键字段 |
| --- | --- | --- |
| `table_info` | 表信息 | `id`、`name`、`role`（fact/dim）、`description` |
| `column_info` | 字段信息 | `id`、`name`、`type`、`role`（primary_key/foreign_key/measure/dimension）、`examples`、`description`、`alias`、`table_id` |
| `metric_info` | 指标信息 | `id`、`name`、`description`、`relevant_columns`、`alias` |
| `column_metric` | 字段-指标关联 | `column_id`、`metric_id` |

### 2. 向量索引（Qdrant）

| Collection | 内容 | 用途 |
| --- | --- | --- |
| `column_info_collection` | 字段名 + 别名 + 描述 + 示例 → 向量 | 字段语义召回（`recall_column`） |
| `metric_info_collection` | 指标名 + 别名 + 描述 → 向量 | 指标语义召回（`recall_metric`） |

向量维度 `embedding_size = 1024`，与 `bge-large-zh-v1.5` 对齐。

### 3. 全文索引（Elasticsearch）

| Index | 字段 | 分析器 | 用途 |
| --- | --- | --- | --- |
| `value_index` | `value`（维度字段取值） | `ik_max_word` | 取值召回（`recall_value`），如「华东」「北京」这类实体词 |

### 4. 元数据构建

`conf/meta_config.yaml` 用声明式的方式描述整个数仓（表、字段角色、别名、描述、指标口径），构建脚本会：

```text
meta_config.yaml
      │
      ├─► MySQL: table_info / column_info / metric_info / column_metric
      ├─► Qdrant: column_info_collection / metric_info_collection（批量向量化后 upsert）
      └─► ES: value_index（维度字段取值 + IK 分词）
```

示例仓库包含 `dim_region`、`dim_customer`、`dim_product`、`dim_date`、`fact_order` 五张表，以及 `GMV`、`AOV` 两个指标。

---

## 问数智能体

12 个节点，按「召回 → 融合 → 过滤 → 增强 → 生成 → 校验 → 纠错 → 执行」组织：

| 节点 | 职责 |
| --- | --- |
| `extract_keywords` | 从用户问题中抽取检索关键词 |
| `recall_column` | LLM 扩展字段相关关键词 → 逐词向量化 → Qdrant 检索字段 → 按 id 去重 |
| `recall_value` | 关键词 → ES 全文检索维度字段取值 |
| `recall_metric` | LLM 扩展指标相关关键词 → Qdrant 检索指标定义 |
| `merge_retrieved_info` | 三路结果合并、按表聚合，形成候选表结构 |
| `filter_table` | 用 LLM 从候选表中筛出与问题相关的表 |
| `filter_metric` | 用 LLM 筛出相关指标（与 `filter_table` 并行） |
| `add_extra_context` | 注入日期/星期/季度、数据库方言与版本等上下文 |
| `generate_sql` | 将表结构（YAML）、指标（YAML）、上下文与问题组装 Prompt，生成 SQL |
| `validate_sql` | 校验 SQL 合法性（如 EXPLAIN），产出 `error` 信息 |
| `correct_sql` | 携带错误信息重新生成 SQL |
| `run_sql` | 在数仓 `dw` 中执行 SQL，通过 SSE 推送结果 |

路由逻辑：`validate_sql` 无错误直接 `run_sql`；有错误先走 `correct_sql` 再执行。

---

## 接口说明

### `GET /`

返回前端问数页面（`web/index.html`），不参与 OpenAPI 文档；页面通过下面的 `POST /api/query` 获取数据。

### `POST /api/query`

请求：

```json
{ "query": "统计华北地区的销售总额" }
```

响应：`text/event-stream`，每个事件是一行 `data: {json}`。

| 事件类型 | 载荷 | 说明 |
| --- | --- | --- |
| `progress` | `{"type":"progress","step":"召回字段信息","status":"running\|success\|error"}` | 节点进度 |
| `result` | `{"type":"result","data":[...]}` | SQL 执行结果 |
| `error` | `{"type":"error","message":"..."}` | 异常信息 |

调用示例：

```bash
curl -N -X POST http://127.0.0.1:8000/api/query \
  -H "Content-Type: application/json" \
  -d '{"query":"统计华北地区的销售总额"}'
```

```text
data: {"type": "progress", "step": "抽取关键词", "status": "running"}
data: {"type": "progress", "step": "抽取关键词", "status": "success"}
...
data: {"type": "result", "data": [{"region_name": "华北", "gmv": 123456.78}]}
```

---

## 目录结构

```text
data-agent/
├── app/
│   ├── agent/                 # 问数智能体
│   │   ├── nodes/             # 12 个节点（召回 / 过滤 / 生成 / 校验 / 执行）
│   │   ├── graph.py           # LangGraph 状态图定义
│   │   ├── state.py           # 图状态
│   │   ├── context.py         # 运行时上下文（各 Repository 注入）
│   │   └── llm.py             # LLM 客户端
│   ├── api/                   # FastAPI 路由 / 依赖注入 / lifespan
│   ├── clients/               # MySQL / Qdrant / ES / Embedding 客户端管理器
│   ├── conf/                  # 配置加载（OmegaConf + dataclass）
│   ├── core/                  # 日志、请求上下文
│   ├── entities/              # 领域实体
│   ├── models/                # SQLAlchemy 模型
│   ├── prompt/                # Prompt 加载器
│   ├── repositories/          # 数据访问层（mysql / qdrant / es）
│   ├── scripts/               # build_meta_knowledge.py 元数据构建入口
│   └── services/              # 元数据构建 / 查询服务
├── conf/
│   ├── app_config.example.yaml  # 应用配置模板（复制为 app_config.yaml）
│   └── meta_config.yaml         # 数仓元数据声明（表 / 字段 / 指标）
├── docker/
│   ├── docker-compose.yaml      # MySQL / ES / Kibana / Qdrant / Embedding
│   ├── elasticsearch/           # 含 IK 插件的 ES 镜像
│   ├── embedding/               # bge-large-zh-v1.5 模型挂载目录（模型不入库）
│   └── mysql/                   # meta.sql / dw.sql 初始化脚本
├── prompts/                     # 各节点提示词模板
├── web/
│   └── index.html               # 前端单页：问数界面（GET / 返回）
├── main.py                      # FastAPI 入口（含 / 页面路由）
├── pyproject.toml
└── uv.lock
```

---

## 快速开始

### 环境要求

| 依赖 | 说明 |
| --- | --- |
| Python | 3.12+，包管理 [uv](https://docs.astral.sh/uv/) |
| Docker / Compose | 运行 MySQL、ES、Kibana、Qdrant、Embedding |
| 内存 | 建议 ≥ 16 GB（ES + TEI + MySQL 同时运行） |
| 大模型 | OpenAI 兼容 API（默认 DeepSeek）的 Key |

### 1. 启动依赖服务

```bash
cd docker
docker compose up -d
docker compose ps        # 等待 mysql / elasticsearch / qdrant / embedding 全部 healthy
```

首次启动 MySQL 会自动执行 `docker/mysql/meta.sql` 与 `docker/mysql/dw.sql`，创建 `meta`、`dw` 两个库与演示数据。

### 2. 准备 Embedding 模型

TEI 容器会把 `docker/embedding/bge-large-zh-v1.5` 挂载为模型目录，模型权重体积约 1.2 GB，**不随仓库分发**，需自行下载：

```bash
# 任选其一
huggingface-cli download BAAI/bge-large-zh-v1.5 --local-dir docker/embedding/bge-large-zh-v1.5
# 或使用 modelscope
modelscope download --model BAAI/bge-large-zh-v1.5 --local_dir docker/embedding/bge-large-zh-v1.5
```

放好后 `docker compose restart embedding`，验证：

```bash
curl http://127.0.0.1:8081/health
```

### 3. 配置应用

```bash
cp conf/app_config.example.yaml conf/app_config.yaml
# 修改 conf/app_config.yaml：MySQL 密码、LLM api_key（若改了 compose 端口也一并修改）
```

### 4. 安装依赖

```bash
uv sync
```

### 5. 构建元数据知识库

```bash
uv run python -m app.scripts.build_meta_knowledge -c conf/meta_config.yaml
```

执行后 `meta` 库四张表有数据、Qdrant 出现 `column_info_collection` / `metric_info_collection`、ES 出现 `value_index`。

### 6. 启动服务

```bash
uv run uvicorn main:app --host 127.0.0.1 --port 8000
```

浏览器打开 <http://127.0.0.1:8000/> 就是问数界面；接口文档在 <http://127.0.0.1:8000/docs>。

### 7. 试一句

```bash
curl -N -X POST http://127.0.0.1:8000/api/query \
  -H "Content-Type: application/json" \
  -d '{"query":"统计华北地区的销售总额"}'
```

---

## 配置说明

### `conf/app_config.yaml`

| 分组 | 字段 | 说明 |
| --- | --- | --- |
| `logging` | `file/console` | 日志输出、级别、轮转与保留 |
| `db_meta` | `host/port/user/password/database` | 元数据库（`meta`） |
| `db_dw` | 同上 | 数据仓库（`dw`），SQL 实际执行库 |
| `qdrant` | `host/port/embedding_size` | 向量库；`embedding_size` 必须等于向量模型维度 |
| `embedding` | `host/port/model` | TEI 服务地址与模型名 |
| `es` | `host/port/index_name` | ES 地址；取值索引实际名称见 `value_es_repository.py`（`value_index`） |
| `llm` | `model_name/api_key/base_url` | 大模型配置，OpenAI 兼容即可 |

### `conf/meta_config.yaml`

声明数仓语义：`tables[].name/role/description`，`columns[].name/role/description/alias/sync`，`metrics[].name/description/relevant_columns/alias`。其中 `sync: true` 表示该字段取值需要同步到 ES 全文索引。

---

## 开发与质量检查

仓库自带 GitHub Actions（`.github/workflows/ci.yml`），每次 push / PR 会跑两个 job：

| Job | 内容 |
| --- | --- |
| Ruff 静态检查 | `uvx ruff check .`（配置见 `pyproject.toml` 的 `[tool.ruff]`，只查语法、未定义名称、未使用导入等真问题） |
| 导入与语法检查 | 按 `uv.lock` 装依赖 → 用示例配置生成 `conf/app_config.yaml` → `compileall` 全量语法检查 → `import main` 与 LangGraph 图加载 |

本地等价命令：

```bash
uvx ruff check .                      # 静态检查
uv sync --frozen --no-install-project # 按锁文件安装
cp conf/app_config.example.yaml conf/app_config.yaml
.venv/bin/python -m compileall -q app main.py
.venv/bin/python -c "import main"
```

---

## 常见问题

**Q：`build_meta_knowledge` 报连接失败？**
按顺序确认：MySQL 容器 healthy（`docker compose ps`）→ `conf/app_config.yaml` 的账号密码与 compose 一致 → Qdrant `:6333`、ES `:9200`、Embedding `:8081` 均可访问。

**Q：ES 启动失败 / 中文分词不对？**
ES 镜像是基于官方 8.19.10 自行构建并安装 IK 插件（`docker/elasticsearch/plugins/*.zip`），首次 `docker compose up` 会重新构建，耗时较长；Kibana 在 `:5601` 可查看 `value_index` 数据。

**Q：Embedding 服务返回 404 或维度不匹配？**
确认模型目录挂载正确（容器内 `MODEL_ID=/models/bge-large-zh-v1.5`），且 `qdrant.embedding_size = 1024`。换模型时必须同步修改该值并重建集合。

**Q：生成的 SQL 跑到不存在的表？**
检查 `meta_config.yaml` 与实际 `dw` 库结构是否一致，并重新执行元数据构建；`filter_table` 只会在召回并确认过的表里选。

**Q：能换成别的数据库吗？**
执行层目前是 MySQL（`DWMySQLRepository` + `asyncmy`）。换库需要替换该 Repository 的方言与连接配置，并在 `add_extra_context` 中同步 `db_info`。

---

## Roadmap

- [ ] 查询结果结构化输出与图表渲染（柱状/折线/表格）
- [ ] 多轮对话与上下文改写（指代、追问）
- [ ] SQL 执行结果缓存与查询限流
- [ ] 数据权限与行级安全（RLS）
- [ ] 前端页面（对话 + 结果可视化）
- [ ] NL2SQL 评测集与执行准确率（EX）回归
- [ ] 元数据增量同步（改动只重建受影响的表）

---

## 相关文档

| 文档 | 内容 |
| --- | --- |
| [架构与智能体](docs/architecture.md) | 分层结构、12 节点契约、状态字段、元数据知识库与关键设计 |
| [API 参考](docs/api.md) | `GET /`、`POST /api/query` 的请求/响应、SSE 事件与前端消费示例 |
| [部署与运维](docs/deployment.md) | Docker 依赖、模型准备、元数据构建、Nginx、故障排查 |
| [在线 Demo](https://0721master-yhs.github.io/data-agent/demo/) | 真实前端 + 模拟 SSE 的可交互演示 |
| [文档站首页](https://0721master-yhs.github.io/data-agent/) | 上述文档的统一入口 |

---

## 说明

- 本项目为课程实战项目的工程实现与整理，代码以仓库为准。
- 未入库内容：`conf/app_config.yaml`（含密钥）、`.venv/`、`logs/`、`docker/embedding/bge-large-zh-v1.5/`（1.2 GB 模型权重）。
- 许可证：MIT，见 [LICENSE](LICENSE)。
