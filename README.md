# web-search

Tavily / Exa / Firecrawl 的自托管开源替代方案。无需任何付费 API Key，支持 AI Agent 集成。

## 功能概览

| 功能 | 描述 | 对标 |
|---|---|---|
| `search`  | 多引擎搜索，返回 `{title, url, snippet, score}` 列表 | Tavily `/search`、Exa `/search`、Firecrawl `/search` |
| `extract` | 抓取 URL，去除广告/导航/模板，返回纯净 Markdown | Firecrawl `/scrape`、Exa `/contents`、Tavily `/extract` |
| `answer`  | 搜索 → 提取 Top-K → 综合生成带引用的答案 | Tavily `answer=true`、Exa `/answer` |
| `crawl`   | 从种子 URL 按广度优先爬取同域页面，遵守 robots.txt | Firecrawl `/crawl` + `/map` |

## 搜索引擎

支持 7 个引擎，`--engine auto` 根据查询语言自动选择（中文走百度，其他走 DuckDuckGo）。

| 引擎 | 需要 Key | 地区 | 说明 |
|---|---|---|---|
| `duckduckgo` | 否 | 全球 | 英文查询默认引擎，稳定 |
| `bing` | 否 | 全球 | HTML 抓取，DDG 被封时的第一备用 |
| `brave` | 否 | 全球 | HTML 抓取，摘要质量较好 |
| `baidu` | 否 | 中国 | 中文查询默认引擎 |
| `sogou` | 否 | 中国 | 备用中文引擎，微信/知乎内容丰富 |
| `searxng` | 否 | 可配置 | 多引擎聚合，RRF 排名融合，最稳健但最慢 |
| `bing_api` | **是** | 全球 | 需设置 `BING_SEARCH_V7_KEY`，可选 |

**自动兜底：** 主引擎返回空结果时自动切换备用引擎（英文：`bing → brave → duckduckgo`；中文：`sogou → bing`），无需手动干预。

## 快速开始

```bash
# 1. 安装依赖（一次性）
pip install -r scripts/requirements.txt

# 2. 搜索
python -m scripts.search "Claude Code 插件" --engine auto --limit 5 --json

# 3. 提取页面为 Markdown
python -m scripts.extract https://docs.anthropic.com/claude-code --json

# 4. 一键研究问答（含引用）
python -m scripts.answer "Claude Sonnet 4.6 的上下文窗口是多少" --top-k 3

# 5. 爬取文档站
python -m scripts.crawl https://docs.example.com --max-pages 50 --same-host --json
```

从 skill 根目录运行，使 `python -m scripts.<tool>` 能正确解析包路径。

## 依赖

```
httpx[http2]>=0.27
selectolax>=0.3.21
readability-lxml>=0.8.1
markdownify>=0.13
lxml>=5.1
charset-normalizer>=3.3
```

首次导入时会自动检测并安装缺失的依赖（通过 `scripts/__init__.py` 中的 `_ensure_deps()`），无需手动操作。

## 环境变量

所有配置通过环境变量传入，不接受命令行明文密钥。

| 变量 | 用途 | 是否必填 |
|---|---|---|
| `BING_SEARCH_V7_KEY` | 启用 `bing_api` 引擎 | 否 |
| `SEARXNG_URL` | 指定 SearXNG 实例地址 | 否（默认用公共实例，建议自托管） |
| `WEB_SEARCH_USER_AGENT` | 自定义 User-Agent | 否 |
| `WEB_SEARCH_TIMEOUT` | 请求超时秒数 | 否（默认 15s） |
| `WEB_SEARCH_PROXY` | 代理地址，如 `http://127.0.0.1:7890` | 否 |

## 输出格式

所有工具输出相同 JSON 结构，便于管道串联：

```json
{
  "query": "...",
  "engine": "duckduckgo",
  "results": [
    {"title": "...", "url": "https://...", "snippet": "...", "score": null, "published": null}
  ],
  "took_ms": 812
}
```

`extract`、`answer`、`crawl` 在此基础上增加字段（`markdown`、`answer`、`citations`、`sitemap`）。

## 集成到 Agent

### 方式一：Python 直接导入（推荐）

```python
import sys
sys.path.insert(0, "/path/to/web-search")

from scripts.search import search
from scripts.extract import extract
from scripts.answer import answer
from scripts.crawl import crawl

hits = search("langgraph vs autogen", limit=5)
doc = extract(hits[0]["url"])
report = answer("langgraph 有哪些优势？", top_k=3)
sitemap = crawl("https://langchain-ai.github.io/langgraph/", mode="map", max_pages=30)
```

### 方式二：Subprocess（语言无关）

```python
import json, subprocess

def search_tool(query: str, limit: int = 5) -> dict:
    proc = subprocess.run(
        ["python", "-m", "scripts.search", query, "--limit", str(limit), "--json"],
        cwd="/path/to/web-search",
        capture_output=True, text=True, timeout=30,
    )
    return json.loads(proc.stdout)
```

### 方式三：OpenAI / Anthropic Function Calling

使用 `assets/tool-schemas.json` 中预置的 JSON Schema，直接粘贴到 Agent 配置：

```python
import anthropic, json

with open("assets/tool-schemas.json") as f:
    tools = json.load(f)["anthropic"]

client = anthropic.Anthropic()
resp = client.messages.create(
    model="claude-sonnet-4-6",
    max_tokens=4096,
    tools=tools,
    messages=[{"role": "user", "content": "帮我总结 LangGraph 最新动态"}],
)
```

Tool Dispatcher：

```python
def dispatch(name: str, args: dict) -> dict:
    if name == "search":  return {"results": search(**args)}
    if name == "extract": return extract(**args)
    if name == "answer":  return answer(**args)
    if name == "crawl":   return crawl(**args)
    raise ValueError(f"unknown tool: {name}")
```

## 何时用哪个工具

- **一次性研究问答** → `answer`
- **获取候选 URL 列表** → `search`
- **提取某个已知页面的内容** → `extract`
- **爬取 `docs.foo.com/` 下的所有页面** → `crawl`

## 常见问题

| 症状 | 原因 | 解决方法 |
|---|---|---|
| 所有引擎返回空结果 | HTML 结构变更（DOM drift） | 更新 `engines/<name>.py` 中的 CSS 选择器 |
| JS 渲染页面内容为空 | `extract` 默认静态抓取 | 使用 `--render`（需安装 `playwright`） |
| 中文页面出现乱码 | 编码检测失败 | 传入 `--encoding gbk` |
| 频繁被限速 | 单 IP 高频请求 | 设置 `WEB_SEARCH_PROXY` 或切换 `--engine searxng` |
| `ModuleNotFoundError` | 依赖未安装 | `pip install -r scripts/requirements.txt` |

## 项目结构

```
web-search/
├── SKILL.md                      # AI Agent 使用指南
├── scripts/
│   ├── requirements.txt          # 运行时依赖
│   ├── search.py                 # 多引擎搜索调度器
│   ├── extract.py                # URL → Markdown
│   ├── answer.py                 # 搜索 + 提取 + 综合问答
│   ├── crawl.py                  # 广度优先爬虫
│   ├── _http.py                  # 共享 HTTP 客户端（重试、UA 轮换、代理）
│   ├── _parsing.py               # HTML → 文本工具函数
│   └── engines/
│       ├── duckduckgo.py
│       ├── bing.py
│       ├── brave.py
│       ├── baidu.py
│       ├── sogou.py
│       ├── searxng.py
│       └── bing_api.py
├── references/
│   ├── api-reference.md          # 完整 CLI 参数和 Python API 文档
│   ├── providers.md              # 各引擎的 DOM 选择器说明
│   └── integration.md            # Agent 框架集成示例
├── assets/
│   └── tool-schemas.json         # 可直接使用的 OpenAI/Anthropic tool schema
└── tests/                        # 单元测试 + 集成测试
```

## 不支持的场景

- **付费 API 透传**：本项目是 Tavily/Exa/Firecrawl 的开源替代，不调用其商业 API
- **登录墙后的内容**：所有抓取以匿名客户端身份进行
- **默认 LLM 合成**：`answer` 默认使用抽取式摘要；如需 LLM 润色，覆盖 `answer.synthesize()` 函数

## License

MIT
