---
title: API 参考
---

# API 参考

服务地址默认 `http://127.0.0.1:8000`，交互式文档见 `/docs`。

## 1. 页面

### `GET /`

返回问数前端页面 `web/index.html`（不参与 OpenAPI 文档）。页面内部再调用下面的 `/api/query`。

## 2. 问数接口

### `POST /api/query`

请求头：`Content-Type: application/json`

```json
{ "query": "统计各大区的销售总额和客单价" }
```

响应：`200`，`Content-Type: text/event-stream`，按行返回 `data: {json}`。

| 事件 `type` | 载荷 | 触发时机 |
| --- | --- | --- |
| `progress` | `step`、`status`（`running` / `success` / `error`） | 每个节点开始与结束 |
| `result` | `data`：`list[dict]`，SQL 执行结果 | `run_sql` 成功 |
| `error` | `message`：错误信息 | 工作流抛异常 |

示例（截断）：

```text
data: {"type": "progress", "step": "抽取关键词", "status": "running"}
data: {"type": "progress", "step": "抽取关键词", "status": "success"}
data: {"type": "progress", "step": "召回字段信息", "status": "running"}
...
data: {"type": "result", "data": [{"region_name": "华北", "gmv": 1286430.5, "aov": 268.42}]}
```

带错误的示例：

```text
data: {"type": "error", "message": "Access denied for user 'root'@'localhost'"}
```

> 该接口即使工作流出错也返回 HTTP 200，错误信息在流内以 `error` 事件给出，客户端需要自行判断。

## 3. 调用示例

**命令行**

```bash
curl -N -X POST http://127.0.0.1:8000/api/query \
  -H "Content-Type: application/json" \
  -d '{"query":"统计各大区的销售总额"}'
```

**浏览器（fetch + ReadableStream）**

```js
const res = await fetch('/api/query', {
  method: 'POST',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({query: '统计各大区的销售总额'})
});
const reader = res.body.getReader();
const decoder = new TextDecoder();
let buffer = '';

while (true) {
  const {done, value} = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, {stream: true});
  const parts = buffer.split('\n\n');
  buffer = parts.pop();
  for (const part of parts) {
    const line = part.trim();
    if (!line.startsWith('data:')) continue;
    const evt = JSON.parse(line.slice(5).trim());
    // evt.type: progress | result | error
  }
}
```

> 因为接口是 `POST`，浏览器 `EventSource`（仅支持 GET）无法直接使用，必须走 `fetch` 流式读取——仓库里的 `web/index.html` 就是这种实现。

## 4. 事件与状态约定

| 约定 | 说明 |
| --- | --- |
| `status` 取值 | `running` / `success` / `error` |
| 步骤名 | 由节点内 `step = "..."` 决定，与 `app/agent/nodes/*` 一一对应 |
| 结果列名 | 即 SQL 的 `SELECT` 别名，前端按首个对象的 key 生成表头 |
| 同一节点多次推送 | 正常（先 `running` 后 `success`），前端按步骤名覆盖状态 |

## 5. 错误处理建议

- **模型输出非法 SQL**：`validate_sql` 会捕获并交给 `correct_sql`，一般不需要客户端干预。
- **数据库连不上**：流内出现 `error` 事件，前端应展示可读提示并允许重试。
- **超时**：反向代理需放宽读超时（建议 ≥ 120s），否则长查询会被切断。
- **并发**：工作流本身无共享状态（每次请求独立构造 State 与 Context），可安全并发。
