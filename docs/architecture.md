# Architecture

## Components

```mermaid
flowchart TB
    subgraph Client["Browser"]
        UI["Search UI<br/>search bar + model picker"]
    end

    subgraph MCPClients["MCP clients"]
        AGENT["Claude Code / Claude Desktop<br/>or any MCP client"]
    end

    subgraph MCPServer["MCP server (mcp/server.py)"]
        TOOLS["search_products, search_products_by_keyword,<br/>get_search_results, list_shops, list_llm_providers"]
    end

    subgraph App["Quart web app (webapp/)"]
        NL["/api/shop/nl_search<br/>natural-language search"]
        SEARCH["/api/shop/search<br/>structured search"]
        RESULT["/api/get_result<br/>job polling"]
        PROVIDERS["webapp/llm_providers.py<br/>provider abstraction"]
    end

    subgraph LLMs["LLM providers (pick one per request)"]
        ANTH["Anthropic<br/>Claude"]
        OAI["OpenAI<br/>GPT / Codex"]
        GEM["Gemini<br/>Google - cascades through<br/>free-tier models on 404/429/503"]
        DS["DeepSeek"]
        GROQ["Groq"]
        MIS["Mistral"]
        NORMAL["Normal Search<br/>no LLM - plain keyword"]
    end

    subgraph Jobs["Async job (tasks/, db/)"]
        FACTORY["ResultsFactory<br/>tasks/results_factory.py"]
        JOBTBL[("Job table<br/>status per shop")]
    end

    subgraph Spiders["Scrapy spiders (shops/), one per shop"]
        DEFAULT["Scrapy's own downloader<br/>(default)"]
        DIRECT["direct_fetch<br/>requests library"]
        BROWSER["browser_fetch<br/>headless Chrome (Playwright)<br/>or Firefox (Selenium + geckodriver)<br/>per BROWSER_FETCH_ENGINE"]
    end

    STORE[("Retail site<br/>e.g. Amazon, Nike, Newegg")]
    DB[("Postgres<br/>ShoppedData, Job, APIUsage")]

    UI -- "free-text query" --> NL
    UI -- "shop/sort/accuracy params" --> SEARCH
    UI -- "poll" --> RESULT

    AGENT -- "stdio (MCP)" --> TOOLS
    TOOLS -- "HTTP + x-api-key:<br/>submit, then poll" --> NL & SEARCH & RESULT

    NL -- "provider id, or auto" --> PROVIDERS
    PROVIDERS --> ANTH & OAI & GEM & DS & GROQ & MIS & NORMAL
    ANTH & OAI & GEM & DS & GROQ & MIS -- "parsed keyword,<br/>shops, sort, accuracy" --> NL
    NORMAL -- "query text as-is,<br/>all active shops" --> NL
    NL --> SEARCH

    SEARCH --> FACTORY
    FACTORY --> JOBTBL
    FACTORY -- "spawns up to<br/>MAX_CONCURRENT_SHOPS shops<br/>at once (bounded pool);<br/>browser_fetch shops<br/>capped separately, smaller" --> Spiders

    DEFAULT -.->|"blocked by<br/>most sites now"| STORE
    DIRECT -->|"bypasses Scrapy/Twisted<br/>fingerprinting"| STORE
    BROWSER -->|"real browser,<br/>fingerprint-matched<br/>sec-ch-ua"| STORE

    Spiders -- "scraped items" --> DB
    RESULT -- "reads" --> DB
```

## Request flow: natural-language search

```mermaid
sequenceDiagram
    participant U as Browser
    participant A as Quart app
    participant L as LLM provider
    participant J as ResultsFactory / Job
    participant S as Scrapy spider
    participant D as Postgres

    U->>A: GET /api/shop/nl_search?q=...&provider=...
    alt provider = normal
        A->>A: use q verbatim as keyword, all active shops
    else provider = anthropic/openai/gemini/deepseek/groq/mistral
        A->>L: parse query into JSON schema
        L-->>A: {search_keyword, shops, sort, match_accuracy}
        Note over A,L: any 4xx/5xx from the SDK names the real<br/>cause instead of a generic "could not understand" message
    end
    A->>J: validate_params + start_async_requests
    J->>D: create Job row (status: started)
    par per shop, bounded concurrency
        J->>S: subprocess.call("scrapy crawl <SHOP> ...")
    end
    S->>S: fetch via default / direct_fetch / browser_fetch
    S->>D: save ShoppedData rows, update Job status
    loop client polls
        U->>A: GET /api/get_result?job_id=...
        A->>D: query ShoppedData + Job status
        D-->>A: rows + status
        A-->>U: {status, data}
    end
```

## Why spiders have three transport tiers

Most retail sites now fingerprint scrapers below the HTTP layer, so a single
transport doesn't work everywhere. Each spider in `shops/` opts into whichever
tier it actually needs, in `shop_base.py`:

| Tier | Flag | How | Used for |
|---|---|---|---|
| Default | *(none)* | Scrapy's own (Twisted) downloader | Sites with no meaningful bot detection (e.g. Newegg) |
| Direct | `use_direct_fetch = True` | Python `requests`, bypassing Scrapy/Twisted's network stack | Sites that fingerprint Twisted's connection signature specifically, but not a plain HTTP client (e.g. Macy's, TJ Maxx) |
| Browser | `use_browser_fetch = True` | A real headless browser. By default Chrome via Playwright (installed Chrome channel, `sec-ch-ua` matched to the User-Agent); with `BROWSER_FETCH_ENGINE=firefox`, the installed Firefox via Selenium + geckodriver | Sites with JS challenges or Client-Hints fingerprinting that block the other two (e.g. Amazon, Walmart, ASOS, Zara) |

The Firefox engine exists because current Chrome (and Playwright's bundled Node.js
driver) won't launch at all on older OS releases such as macOS 12, which would
otherwise leave every browser shop dead on those machines. It is a compatibility
fallback, not a way around bot detection: it has none of the Chrome path's
fingerprint matching, reports `navigator.webdriver = true`, and sites like Amazon
and Walmart answer it with block or challenge pages. WebDriver doesn't expose the
HTTP status either, so Firefox responses always come back as 200 and a block page
shows up as the spider parsing zero items. Production (Docker on Linux) keeps the
default Chrome engine.

Each search runs every active shop's spider concurrently rather than one at a
time (`ResultsFactory.start_search`, bounded by `MAX_CONCURRENT_SHOPS`), with a
separate, smaller cap (`MAX_CONCURRENT_BROWSER_SHOPS`) just for `browser_fetch`
shops - each one launches a real headless browser process, so letting all of
the general concurrency budget be browser shops at once can spike memory well
past what a small deployment has. A shop whose launch fails doesn't abort the
rest of the search; it's marked `error` and the others keep going.

A dead shop (its site no longer responding at all, not just blocking scrapers)
gets marked `active: False` in `shops/shop_util/shop_setup.py` rather than left
to time out on every search - see the `CUSHINE` entry there for an example.

## MCP server

`mcp/server.py` exposes search to MCP clients such as Claude Code and Claude
Desktop over stdio. It's a thin client of the public HTTP API, not part of the web
app: it imports nothing from `webapp/`, `tasks/` or `db/` and runs in its own venv
(`mcp/.venv`, official `mcp` 2.x SDK). That keeps it free of Postgres, Scrapy and
Playwright, so it can point at a local app or a deployed one just by changing
`SHOPASOURCE_URL`.

The search tools hide the two-stage async job that the web UI handles by polling:

```mermaid
sequenceDiagram
    participant C as MCP client
    participant M as mcp/server.py
    participant A as Quart app

    C->>M: call search_products(query)
    M->>A: GET /api/shop/nl_search?q=...&async=1
    A-->>M: {job_id, interpreted_query}
    loop every 2s until "done" or timeout_seconds (default 90, max 300)
        M->>A: GET /api/get_result?job_id=...
        A-->>M: {status, data, logs}
    end
    M-->>C: trimmed products + job_id (+ note if still in progress)
    C->>M: get_search_results(job_id) later, if it timed out
```

Results are trimmed to title, price, shop, link and a truncated description, since
whole scraped rows would waste the client's context. Without `SHOPASOURCE_API_KEY`
the server borrows the rotating public key from `/api/public_api_key`, as the web
UI does, and refetches it on a 401. `mcp/` deliberately has no `__init__.py`: as a
regular package it would shadow the `mcp` SDK whenever the repo root is on
`sys.path`. Setup and example prompts are in `mcp/README.md`.

## LLM providers

`webapp/llm_providers.py` is a small dispatch layer, not a framework: one
function (`extract_structured`) takes a system prompt, a user message, and a
JSON schema, and returns parsed JSON, regardless of which of the six SDKs
services the call (Anthropic, OpenAI, Gemini, DeepSeek, Groq, Mistral - Groq
reuses the `openai` SDK pointed at its OpenAI-compatible endpoint, the same
way DeepSeek does). Adding another provider means adding one `_extract_x`
function and one entry each in `PROVIDER_LABELS`/`_PROVIDER_KEYS` - nothing
else in the app knows or cares which provider handled a given request.

`/api/llm-providers.json` reports which providers actually have a key
configured on the running server (plus the always-available `normal`
pseudo-provider), which is what populates the model picker in the UI - so the
set of choices a user sees always matches what will actually work.

Gemini specifically retries across a hardcoded list of free-tier models
(`_GEMINI_FALLBACK_MODELS`), newest/most-capable first, rather than calling
just one. Model availability on Gemini's free tier churns often - a model
gets retired (404), hits its quota (429), or is briefly overloaded (503) - so
`_extract_gemini` catches those three statuses specifically and falls through
to the next model down instead of failing the search; any other status (bad
request, auth) propagates immediately since retrying with a different model
wouldn't fix it.

## Search relevance

Every search - LLM-parsed or `normal` - is filtered through
`ResultsFactory.match_sk()` with a minimum match-accuracy floor
(`MIN_MATCH_ACCURACY` in `webapp/nl_search.py`), so a search never runs fully
unfiltered. Without it, a shop that doesn't carry the searched item at all
still contributes its unrelated inventory to the results, and the cheapest of
that junk can end up misleadingly badged as "best price" client-side.
Matching itself uses whole-word boundaries and ignores filler words like
"for"/"with" (`STOPWORDS` in `tasks/results_factory.py`), rather than a plain
substring check, which used to false-positive-match "for" inside "force".

The LLM does a coarser pass before any of that even runs, at the shop-selection
level: `parse_nl_query`'s system prompt lists every active shop alongside its
website domain, and the `shops` field in `_NL_QUERY_SCHEMA` instructs the model
to return only the subset whose actual business plausibly sells that category
of product when the user didn't name a store explicitly (a laptop search
shouldn't hit ZARA or NIKE; a wallet search shouldn't hit NEWEGG) - falling
back to every active shop only if the LLM returns nothing at all. This isn't a
replacement for `match_sk`'s per-item filtering, it's a cheaper filter one
level up: fewer shops means fewer `scrapy crawl` subprocesses spawned per
search, which matters given `MAX_CONCURRENT_SHOPS` already bounds how many can
run at once. `provider="normal"` skips this entirely and always searches every
active shop, since there's no LLM to make the judgment call.

## Operational endpoints

`GET /health` is a liveness check (no api key required). `GET /openapi.json`
serves a machine-readable OpenAPI 3.0 description of the JSON API
(`webapp/openapi_spec.py`), maintained by hand alongside `api.md` since Quart
has no built-in OpenAPI generation.
