---
title: 架构与智能体
---

# 架构与智能体

本文说明掌柜问数的分层结构、12 个节点的职责与契约、状态字段、元数据知识库设计，以及几个关键取舍。概览见仓库 README。

## 1. 分层结构

```text
┌──────────────────────────────────────────────────────────────┐
│ 展示层  web/index.html（GET / 返回）                         │
│         提问 → 展示节点进度 → 渲染结果表格                    │
└───────────────────────────┬──────────────────────────────────┘
                            │ POST /api/query（SSE 流）
┌───────────────────────────▼──────────────────────────────────┐
│ API 层  FastAPI（main.py）                                    │
│         QueryService → graph.astream(stream_mode="custom")    │
└───────────────────────────┬──────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────┐
│ 工作流层 LangGraph StateGraph（12 节点）                      │
└───────────────────────────┬──────────────────────────────────┘
                            │ Repository 注入
┌───────────────────────────▼──────────────────────────────────┐
│ 存储层  MySQL meta（元数据） / MySQL dw（业务数据）           │
│         Qdrant（字段、指标向量） / Elasticsearch（取值全文）  │
└──────────────────────────────────────────────────────────────┘
```

设计要点：

- **元数据即上下文**：模型不看全库 DDL，只看「召回 + 过滤」后的极小上下文，从源头压缩幻觉空间。
- **依赖注入**：各 Repository 通过 `DataAgentContext` 传入图，节点不自己建连接，便于测试与替换。
- **流式优先**：`stream_mode="custom"` + `runtime.stream_writer`，节点内即可推送进度，无需轮询数据库。

## 2. 节点契约

| 节点 | 输入 | 输出 | 说明 |
| --- | --- | --- | --- |
| `extract_keywords` | `query` | `keywords` | LLM 抽取检索关键词 |
| `recall_column` | `keywords`、`query` | `retrieved_column_infos` | 扩展关键词 → 逐词向量化 → Qdrant 检索字段 → 去重 |
| `recall_value` | `keywords` | `retrieved_value_infos` | 关键词 → ES 全文检索维度取值 |
| `recall_metric` | `keywords`、`query` | `retrieved_metric_infos` | 扩展关键词 → Qdrant 检索指标 |
| `merge_retrieved_info` | 三路召回结果 | `table_infos`、`metric_infos` | 按表聚合字段，形成候选结构 |
| `filter_table` | `table_infos`、`query` | `table_infos` | LLM 筛出相关表 |
| `filter_metric` | `metric_infos`、`query` | `metric_infos` | LLM 筛出相关指标（与上一个并行） |
| `add_extra_context` | 过滤结果 | `date_info`、`db_info` | 注入日期/季度与数据库方言、版本 |
| `generate_sql` | 上述上下文 | `sql` | 表结构/指标以 YAML 入 Prompt |
| `validate_sql` | `sql` | `error` | `EXPLAIN` 校验，失败写入错误 |
| `correct_sql` | `sql`、`error` | `sql` | 携带错误重新生成 |
| `run_sql` | `sql` | 流事件 `result` | 在 `dw` 执行并推送结果 |

路由：

```text
generate_sql → validate_sql ─┬─ 无错误 → run_sql → END
                             └─ 有错误 → correct_sql → run_sql → END
```

## 3. 状态字段

`DataAgentState`（TypedDict）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `query` | str | 用户原始问题 |
| `keywords` | list[str] | 抽取的关键词 |
| `retrieved_column_infos` | list[ColumnInfo] | 召回的字段 |
| `retrieved_metric_infos` | list[MetricInfo] | 召回的指标 |
| `retrieved_value_infos` | list[ValueInfo] | 召回的取值 |
| `table_infos` | list[TableInfoState] | 过滤后的表结构 |
| `metric_infos` | list[MetricInfoState] | 过滤后的指标 |
| `date_info` | DateInfoState | 日期、星期、季度 |
| `db_info` | DBInfoState | 方言、版本 |
| `sql` | str | 生成的 SQL |
| `error` | str | 校验错误 |

## 4. 元数据知识库

### MySQL `meta`（4 张表）

| 表 | 作用 |
| --- | --- |
| `table_info` | 表名、类型（fact/dim）、描述 |
| `column_info` | 字段名、类型、角色、示例值、别名、所属表 |
| `metric_info` | 指标名、口径描述、关联字段、别名 |
| `column_metric` | 字段与指标的多对多关系 |

### 向量与全文索引

| 存储 | 名称 | 内容 | 用途 |
| --- | --- | --- | --- |
| Qdrant | `column_info_collection` | 字段名 + 别名 + 描述 + 示例 | 字段语义召回 |
| Qdrant | `metric_info_collection` | 指标名 + 别名 + 描述 | 指标语义召回 |
| ES | `value_index` | 维度字段取值（`ik_max_word`） | 实体词召回，如「华东」 |

向量维度 1024，与 `bge-large-zh-v1.5` 对齐。

### 构建流程

```text
conf/meta_config.yaml
   ├─ 解析表/字段/指标声明（含 sync 标记）
   ├─ 写入 MySQL：table_info / column_info / metric_info / column_metric
   ├─ 批量向量化 → upsert Qdrant 两个集合
   └─ 对 sync=true 的字段，拉取 DISTINCT 取值 → 写入 ES value_index
```

## 5. 关键设计

**为什么多路召回**

单一路径各有盲区：向量召回对「RS-12」这类型号不敏感，全文召回对口语化表达无力。三路互补后由 LLM 过滤，兼顾召回与精度。

**为什么过滤两次**

`merge_retrieved_info` 之后候选表可能仍有十几张。`filter_table` 与 `filter_metric` 并行独立裁剪，既减上下文又避免「指标关联的表被误删」。

**为什么先校验再纠错**

直接执行错误 SQL 既浪费数据库资源又可能触发全表扫描。`validate_sql` 用 `EXPLAIN` 做低成本预检，失败才走 `correct_sql`，通常一次纠错即可收敛。

**上下文预算**

表结构以 YAML 序列化后入 Prompt，字段描述与示例值都在元数据阶段裁剪（`examples` 限条数），避免 Prompt 随表数量线性膨胀。

## 6. 流式协议

```text
POST /api/query
  ├─ data: {"type":"progress","step":"抽取关键词","status":"running"}
  ├─ data: {"type":"progress","step":"抽取关键词","status":"success"}
  ├─ ...
  ├─ data: {"type":"result","data":[{...}]}
  └─ 连接关闭
```

节点通过 `runtime.stream_writer` 写入，`QueryService` 用 `graph.astream(..., stream_mode="custom")` 逐条读出并封装为 SSE。异常时发送 `{"type":"error","message":...}`，不会中断 HTTP 连接。
