# DeepSeek Claude Code Proxy

让 [Claude Code](https://github.com/anthropics/claude-code) 的 Workflow / Agent / WebSearch / WebFetch 功能在 **DeepSeek V4 Pro** 模型下正常工作。

## 问题

DeepSeek V4 Pro 要求 `reasoning_effort` 参数（开启推理），但 Claude Code 的 sub-agent 基础设施（Workflow、Agent、WebSearch、WebFetch）会硬编码 `thinking: { type: "disabled" }`。DeepSeek API 拒绝这个组合：

```
HTTP 400: thinking options type cannot be disabled when reasoning_effort is set
```

结果：所有 sub-agent 功能全部不可用。

## 解决方案

一个 60 行的 Python HTTP 代理，放在 Claude Code 和 DeepSeek API 之间：

```
Claude Code ──→ localhost:9876 ──→ api.deepseek.com
                  ↑
            检测到 thinking:disabled
            从请求体中删除
            流式转发响应（SSE 逐字节）
```

## 安装

```bash
# 1. 下载代理脚本
curl -O https://raw.githubusercontent.com/usher233/deepseek-claude-proxy/main/proxy.py

# 2. 添加到 ~/.bashrc（或 ~/.zshrc）
cat >> ~/.bashrc << 'EOF'

# DeepSeek Claude Code Proxy
if ! pgrep -f "proxy\.py" > /dev/null 2>&1; then
    python3 ~/proxy.py &
    disown
    sleep 0.5
fi
export ANTHROPIC_BASE_URL="http://127.0.0.1:9876"
EOF

# 3. 重启终端，启动 Claude Code
source ~/.bashrc
claude
```

## 工作流验证

安装后在 Claude Code 中测试：

```bash
# Agent 调用
> 用 agent 搜索 NVIDIA 最新股价

# Workflow 调用  
> /effort ultracode
> 并行调研 50 家对冲基金的持仓变动

# WebSearch
> 搜索 Bridgewater 2026 年致股东信
```

全部应该正常工作。

## 原理

```python
# 代理核心逻辑（proxy.py 第 51-57 行）
if isinstance(thinking, dict) and thinking.get('type') == 'disabled':
    del data['thinking']       # ← 删除 thinking 字段
    body = json.dumps(data).encode()
    modified = True
```

- 仅修改 sub-agent 请求（包含 `thinking: disabled` 的请求）
- 主对话请求不受影响（直接透传）
- 响应使用 1 字节逐块读取 + 立即写入，保证 SSE 流式响应不卡顿

## 技术细节

| 特性 | 实现 |
|------|------|
| 流式响应 | `http.client` + `resp.read(1)` 逐字节转发 |
| 并发支持 | `ThreadingHTTPServer` 多线程 |
| 调试模式 | `PROXY_DEBUG=1 python3 proxy.py` |
| 端口 | `127.0.0.1:9876`（仅本地） |
| 超时 | 600 秒 |

## 局限

- Python 的 `http.server` 性能有限，不适合生产环境
- 仅支持 HTTP→HTTPS 转发（Claude Code → DeepSeek）
- 如需支持其他 Anthropic 兼容 API，修改 `UPSTREAM_HOST`

## License

MIT
