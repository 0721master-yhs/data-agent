---
title: 部署与运维
---

# 部署与运维

## 1. 环境要求

| 项 | 建议 |
| --- | --- |
| Python | 3.12+，包管理 [uv](https://docs.astral.sh/uv/) |
| Docker / Compose | 运行 MySQL、Elasticsearch、Kibana、Qdrant、Embedding |
| 内存 | ≥ 16 GB（ES + TEI + MySQL 同时运行） |
| GPU | 可选；TEI 可用 GPU 镜像替换 |
| 磁盘 | ES 与 MySQL 数据卷，建议 ≥ 20 GB |

依赖服务（`docker/docker-compose.yaml`）：

| 服务 | 镜像 | 端口 | 说明 |
| --- | --- | --- | --- |
| mysql | mysql:8.0 | 3306 | 同时承载 `meta` 与 `dw` 库 |
| elasticsearch | 自建（含 IK 插件） | 9200 | 字段取值全文检索 |
| kibana | kibana:8.19.10 | 5601 | ES 可视化（可选） |
| qdrant | qdrant/qdrant:v1.16 | 6333 / 6334 | 字段、指标向量 |
| embedding | text-embeddings-inference:cpu-1.8 | 8081 | bge-large-zh-v1.5 推理服务 |

## 2. 部署步骤

```bash
git clone https://github.com/0721master-yhs/data-agent.git
cd data-agent

# 1) 启动依赖
cd docker && docker compose up -d && cd ..
docker compose -f docker/docker-compose.yaml ps

# 2) 准备向量模型（约 1.2 GB，不入库）
huggingface-cli download BAAI/bge-large-zh-v1.5 --local-dir docker/embedding/bge-large-zh-v1.5
# 或：modelscope download --model BAAI/bge-large-zh-v1.5 --local_dir docker/embedding/bge-large-zh-v1.5
docker compose -f docker/docker-compose.yaml restart embedding

# 3) 配置
cp conf/app_config.example.yaml conf/app_config.yaml
# 修改 MySQL 密码、LLM api_key、embedding 地址

# 4) 安装依赖
uv sync

# 5) 构建元数据知识库
uv run python -m app.scripts.build_meta_knowledge -c conf/meta_config.yaml

# 6) 启动服务
uv run uvicorn main:app --host 127.0.0.1 --port 8000
```

验证：

```bash
curl -s http://127.0.0.1:8000/ -o /dev/null -w "%{http_code}\n"   # 200
curl -N -X POST http://127.0.0.1:8000/api/query \
  -H "Content-Type: application/json" -d '{"query":"统计各大区的销售总额"}'
```

## 3. 配置说明

`conf/app_config.yaml`（模板见 `conf/app_config.example.yaml`）：

| 分组 | 关键项 |
| --- | --- |
| `db_meta` / `db_dw` | MySQL 连接（元数据库 / 数仓库），两者可同实例不同库 |
| `qdrant` | `host`、`port`、`embedding_size`（必须与向量模型维度一致，1024） |
| `embedding` | TEI 服务地址，默认 `localhost:8081` |
| `es` | ES 地址（取值索引名在代码中为 `value_index`） |
| `llm` | `model_name`、`api_key`、`base_url`（OpenAI 兼容） |

`conf/meta_config.yaml`：声明数仓的表、字段、别名、指标口径；`sync: true` 的字段取值会同步进 ES。

## 4. 生产部署建议

**反向代理**

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_buffering off;           # SSE 必须关闭缓冲
        proxy_read_timeout 3600s;
        proxy_set_header Connection "";
    }
}
```

**进程模型**

- 本服务是无状态的：每次请求独立构造 State 与 Context，可安全启用多个 uvicorn worker 或水平扩容。
- 若启用多实例，注意 `conf/app_config.yaml` 与 MySQL/Qdrant/ES 的地址一致。

**安全**

- MySQL 账号最小权限：`meta` 库读写、`dw` 库只读（`run_sql` 只执行 SELECT，但账号层面再兜一层）。
- 不要提交 `conf/app_config.yaml`（已加入 `.gitignore`）。
- LLM API Key 建议通过环境变量或密钥管理注入，避免明文落盘。

**元数据重建**

`build_meta_knowledge` 按 `meta_config.yaml` 覆盖写入，可重复执行；调整了表结构或指标口径后重跑即可。

## 5. 故障排查

| 现象 | 排查方向 |
| --- | --- |
| `build_meta_knowledge` 连接失败 | 容器是否 healthy；`app_config.yaml` 的账号密码与 compose 是否一致 |
| ES 启动失败 | IK 插件包是否存在（`docker/elasticsearch/plugins/`），首次构建耗时较长 |
| Embedding 404 / 维度不匹配 | 模型目录挂载是否正确；`qdrant.embedding_size` 是否 1024 |
| 生成的 SQL 表名不存在 | `meta_config.yaml` 与 `dw` 库结构是否一致，重跑元数据构建 |
| 流式响应卡住 | 反向代理是否开启缓冲；读超时是否过短 |
| 结果为空 | SQL 条件是否过严（如地区名与 `dim_region` 取值不一致） |

## 6. 升级与回滚

```bash
git pull
uv sync                     # 按 uv.lock 对齐
# 若 meta_config.yaml 有变更，重跑 build_meta_knowledge
```

升级前建议备份 MySQL（`meta`、`dw`）与 Qdrant、ES 数据卷。
