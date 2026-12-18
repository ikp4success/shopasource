# shopasource MCP server

Exposes shopasource product search to MCP clients (Claude Code, Claude Desktop, etc.)
over stdio. It's a thin client of the shopasource HTTP API, so it only needs a
reachable shopasource server. It doesn't need Postgres, Scrapy or Playwright.

## Tools

| Tool | What it does |
| --- | --- |
| `search_products(query, provider?, max_results?, timeout_seconds?)` | Plain-English search via `/api/shop/nl_search`. The server's LLM picks the keyword, shops and sort order. |
| `search_products_by_keyword(keyword, shops, sort?, match_accuracy?, ...)` | Exact keyword search on named shops via `/api/shop/search`, with no LLM. |
| `get_search_results(job_id, max_results?, wait_seconds?)` | Fetch (and optionally keep waiting on) results for an earlier search. |
| `list_shops()` | Active shop names, for `search_products_by_keyword`. |
| `list_llm_providers()` | LLM providers the server has keys for, plus `normal` (no LLM). |

Searches are async jobs on the server. The search tools poll `/api/get_result` until
the job is `done` or `timeout_seconds` (default 90, max 300) runs out. On timeout they
return whatever results are in so far, plus a `job_id` for `get_search_results`.
Products are trimmed to title, price, shop, link and a truncated description to keep
responses small.

## Example prompts

Ask in plain English; the client picks the tool.

| Ask | Tool it uses |
| --- | --- |
| "What shops can shopasource search?" | `list_shops` |
| "Which AI models can shopasource use?" | `list_llm_providers` |
| "Find me a cheap leather wallet on Amazon and Target" | `search_products_by_keyword` when shops are named (or `search_products`) |
| "Look for black running shoes under $60" | `search_products` |
| "Search Newegg and Micro Center for a 1TB NVMe SSD, lowest price first" | `search_products_by_keyword` |
| "Compare prices for AirPods across shops and tell me the best deal" | `search_products` |
| "Any more results for that search?" | `get_search_results` (reuses the last `job_id`) |
| "Show only the ones under $30" / "Which is the best value?" | none; the client filters results it already has |

In Claude Code, asking which shops it can search calls `list_shops`, and Claude groups
the result by category:

![Asking Claude Code which shops shopasource can search](../screenshots/mcp-1.png)

Asking which AI models are available calls `list_llm_providers`, and a product search
calls `search_products_by_keyword` once you name the shops:

![Listing LLM providers and searching for a leather wallet on Amazon and Target](../screenshots/mcp-2.png)

A finished search returns real products with prices and links, which Claude can then
filter and compare. Here it reads each JCPenney listing to separate wallets that are
confirmed leather from cheaper ones that don't say:

![Searching JCPenney for a cheap leather wallet, with results grouped by whether the listing confirms leather](../screenshots/mcp-3.png)

Tips:

- **Speed:** the first search for a new keyword runs live scrapers, so it can take a
  minute or two. Repeat searches are served from the Postgres cache and come back
  quickly.
- **Name shops:** naming one or two shops is faster than a broad query. Without an LLM
  key on the server (only `normal` in `list_llm_providers`), a broad query searches
  every active shop.
- **AI search:** start the app with one of `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, etc.,
  so the LLM picks the keyword and the relevant shops instead of searching your exact
  text everywhere.

## Setup

The MCP server only forwards calls, so a shopasource app must be running at
`SHOPASOURCE_URL` for the tools to return anything: either a deployed instance, or
locally via `make .venv && make run_db && make run`. You don't start the MCP server
yourself. The MCP client launches `mcp/server.py` when it needs it.

```bash
make test_mcp          # builds mcp/.venv (own venv, Python 3.10+) and runs the tests
make add_mcp_claude    # registers it with Claude Code
make mcp_inspect       # or poke at the tools in the MCP Inspector web UI
```

All three accept `SHOPASOURCE_URL=...` and `SHOPASOURCE_API_KEY=...`. The Makefile
uses the same interpreter as the app venv (`PYTHON`, Python 3.13 when it can find
one, including a uv-managed one); override with `MCP_PYTHON=/path/to/python`.
It installs with `--only-binary cryptography` (`PIP_INSTALL_OPTS`), because older
macOS releases have no prebuilt wheel for the newest `cryptography` and pip would
otherwise try to build it from Rust source.

### Environment

| Variable | Default | |
| --- | --- | --- |
| `SHOPASOURCE_URL` | `http://localhost:5003` | Base URL of a running shopasource app. |
| `SHOPASOURCE_API_KEY` | *(unset)* | The server's `API_KEY`. If unset, the MCP server borrows the rotating public key from `/api/public_api_key`, the same way the web UI does. That key is rate limited per caller IP. |

### Claude Code

`make add_mcp_claude` runs this for you. `-s user` makes the server load in every
Claude Code session; without it, the server is registered at Claude Code's default
`local` scope and only loads in sessions opened in the directory you ran it from.
Restart Claude Code or reload the window afterwards, then check with `/mcp`.

```bash
claude mcp add -s user shopasource \
  -e SHOPASOURCE_URL=http://localhost:5003 \
  -e SHOPASOURCE_API_KEY=yourkey \
  -- /absolute/path/to/shopasource/mcp/.venv/bin/python /absolute/path/to/shopasource/mcp/server.py
```

### Claude Desktop (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "shopasource": {
      "command": "/absolute/path/to/shopasource/mcp/.venv/bin/python",
      "args": ["/absolute/path/to/shopasource/mcp/server.py"],
      "env": {
        "SHOPASOURCE_URL": "http://localhost:5003",
        "SHOPASOURCE_API_KEY": "yourkey"
      }
    }
  }
}
```

## Troubleshooting

- **`/mcp` shows "Connecting…"**: the server takes a couple of seconds to start; reopen
  `/mcp`. If it stays that way, read the newest log in
  `~/Library/Caches/claude-cli-nodejs/<project>/mcp-logs-shopasource/`.
- **Tools work but searches return nothing**: check that the app is up
  (`curl localhost:5003/health`).
- **Some shops never return results when running locally**: shops with
  `use_browser_fetch = True` (Amazon, Walmart, TJMaxx, ASOS, 6pm, Kmart, Zara, Champs
  Sports, Fashion Nova) scrape through Playwright and the installed Google Chrome. Both
  need a newer macOS than 12 (Monterey). On those Macs, run the app in Docker
  (`make run_docker`) or point `SHOPASOURCE_URL` at a deployed instance; the other
  shops work either way. `BROWSER_FETCH_ENGINE=firefox make run` switches those shops
  to the installed Firefox, which does run on macOS 12. With Firefox, 6pm, TJMaxx, Zara,
  ASOS and Fashion Nova return results; Amazon and Walmart detect automated Firefox and
  return block pages, so expect no results from them.

## Notes

- `mcp/` intentionally has no `__init__.py`. As a regular package it would shadow the
  `mcp` SDK whenever the repo root is on `sys.path` (e.g. under `conftest.py`). Run
  `server.py` as a script; tests load it by file path.
- Tests: `pytest -q tests/test_mcp_server.py`. They use `httpx.MockTransport`, so no
  running server is needed.
