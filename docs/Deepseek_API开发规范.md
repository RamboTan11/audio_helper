# DeepSeek API 开发规范

> 来源：DeepSeek 官方 API 文档 (api-docs.deepseek.com)
> 更新日期：2026-06-14

---

## 基础信息

| 项目 | 值 |
| --- | --- |
| Base URL (OpenAI 格式) | `https://api.deepseek.com` |
| API Key | 从 DeepSeek 开放平台申请 |
| 当前推荐模型 | `deepseek-v4-pro`、`deepseek-v4-flash` |
| 最大上下文 | 1M tokens |
| 最大输出 | 384K tokens |

> **注意**：`deepseek-chat` 和 `deepseek-reasoner` 将于 **2026-07-24** 停用，分别对应 `deepseek-v4-flash` 的非思考模式与思考模式。

---

## 模型对比

| 特性 | deepseek-v4-flash | deepseek-v4-pro |
| --- | --- | --- |
| 价格（输入/百万tokens） | 1元 | 3元 |
| 价格（输出/百万tokens） | 2元 | 6元 |
| 并发限制 | 2500 | 500 |
| 思考模式 | 支持 | 支持 |
| Json Output | 支持 | 支持 |
| Tool Calls | 支持 | 支持 |

推荐日常使用 `deepseek-v4-flash`，复杂推理使用 `deepseek-v4-pro`。

---

## 调用示例（Python / OpenAI SDK）

```python
from openai import OpenAI

client = OpenAI(
    api_key='sk-xxxxxxxx',
    base_url='https://api.deepseek.com'
)

response = client.chat.completions.create(
    model='deepseek-v4-flash',
    messages=[
        {'role': 'system', 'content': '你是一个助手。'},
        {'role': 'user', 'content': '你好！'}
    ],
    stream=False
)

print(response.choices[0].message.content)
```

---

## 思考模式

通过 `extra_body` 参数控制，无需切换模型 ID：

```python
response = client.chat.completions.create(
    model='deepseek-v4-flash',
    messages=[{'role': 'user', 'content': '问题...'}],
    extra_body={
        'thinking': {'type': 'enabled'},
        'reasoning_effort': 'high'  # 或 'max'
    }
)

# 推理内容（不在 content 中）
print(response.choices[0].message.reasoning_content)
# 最终回答
print(response.choices[0].message.content)
```

`reasoning_effort` 取值：`low` / `high`（默认） / `max`

---

## JSON 模式（结构化输出）

```python
response = client.chat.completions.create(
    model='deepseek-v4-flash',
    messages=[
        {'role': 'user', 'content': '提取以下地址：我在北京天安门，朋友在上海外滩'}
    ],
    response_format={'type': 'json_object'},
    # 在 messages 中告诉模型 JSON 结构
    max_tokens=200
)
```

---

## Tool Calls（函数调用）

```python
response = client.chat.completions.create(
    model='deepseek-v4-flash',
    messages=[{'role': 'user', 'content': '今天杭州天气如何？'}],
    tools=[
        {
            'type': 'function',
            'function': {
                'name': 'get_weather',
                'description': '获取天气',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'city': {'type': 'string', 'description': '城市名'}
                    },
                    'required': ['city']
                }
            }
        }
    ],
    tool_choice='auto'
)

tool_calls = response.choices[0].message.tool_calls
if tool_calls:
    for call in tool_calls:
        print(f"调用工具: {call.function.name}, 参数: {call.function.arguments}")
```

---

## 思考模式 + Tool Calls（需回传 reasoning_content）

> 重要：如果某轮对话中模型执行了工具调用，则后续所有请求都必须把该轮的 `reasoning_content` 带回，否则 API 返回 400。

```python
messages = [{'role': 'user', 'content': '问题...'}]

while True:
    response = client.chat.completions.create(
        model='deepseek-v4-flash',
        messages=messages,
        extra_body={'thinking': {'type': 'enabled'}, 'reasoning_effort': 'high'}
    )

    msg = response.choices[0].message
    messages.append(msg)  # 追加 assistant 消息（包含 reasoning_content）

    if msg.tool_calls:
        # 执行工具并回传结果
        for call in msg.tool_calls:
            tool_result = execute_tool(call.function.name, call.function.arguments)
            messages.append({
                'role': 'tool',
                'tool_call_id': call.id,
                'content': str(tool_result)
            })
    else:
        break

print(msg.content)
```

---

## 错误处理

| 错误码 | 说明 |
| --- | --- |
| 400 | 参数错误，或未回传 `reasoning_content` |
| 401 | API Key 无效 |
| 402 | 余额不足 |
| 429 | 请求过于频繁，超出并发限制 |
| 500 | DeepSeek 服务端错误 |

---

## 最佳实践

1. **优先使用 `deepseek-v4-flash`**，除非需要复杂推理。
2. **启用思考模式处理复杂任务**，但注意 Tool Calls 场景必须回传 `reasoning_content`。
3. **设置合理的 `max_tokens`**，防止输出被截断。
4. **实现重试机制**（429/500 时指数退避）。
5. **不要在日志中打印完整 API Key**。
6. **生产环境使用 Key 管理服务**，不要硬编码。
