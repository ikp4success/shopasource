"""MCP server exposing shopasource product search to MCP clients over stdio.

Talks to a running shopasource web app over its HTTP API rather than importing
webapp/tasks directly, so it needs no Postgres/Scrapy/Playwright locally - only a
reachable SHOPASOURCE_URL.
"""

import asyncio
import os
from typing import Any, Literal, Optional

import httpx

from mcp.server.mcpserver import MCPServer

DEFAULT_URL = "http://localhost:5003"
POLL_INTERVAL_SECONDS = 2.0
DEFAULT_TIMEOUT_SECONDS = 90
MAX_TIMEOUT_SECONDS = 300
PRODUCT_FIELDS = (
    "title",
    "price",
    "numeric_price",
    "shop_name",
    "shop_link",
    "image_url",
    "content_description",
)
DESCRIPTION_LIMIT = 300

mcp = MCPServer("shopasource")


class ShopasourceError(Exception):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message, status)
        self.message = message
        self.status = status

    def __str__(self) -> str:
        return self.message


class ShopasourceClient:
    def __init__(self, base_url: str, api_key: Optional[str] = None, transport=None):
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._configured_key = bool(api_key)
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url, timeout=60.0, transport=self._transport
        )

    async def _key(self, client: httpx.AsyncClient) -> str:
        # Without a configured key, borrow the same rotating public key the web UI
        # fetches - it's rate limited per caller IP, same as a browser user.
        if not self._api_key:
            data = await self._send(client, "/api/public_api_key", auth=False)
            self._api_key = data.get("public_api_key")
            if not self._api_key:
                raise ShopasourceError("Server did not return a public API key.")
        return self._api_key

    async def _send(
        self, client: httpx.AsyncClient, path: str, params=None, auth=True
    ) -> Any:
        headers = {"x-api-key": await self._key(client)} if auth else {}
        try:
            resp = await client.get(path, params=params, headers=headers)
        except httpx.HTTPError as ex:
            raise ShopasourceError(
                f"Could not reach shopasource at {self.base_url}: {ex}"
            ) from ex
        try:
            data = resp.json()
        except ValueError:
            data = None
        if resp.status_code >= 400:
            message = data.get("error") if isinstance(data, dict) else None
            raise ShopasourceError(
                message or f"HTTP {resp.status_code} from {path}", resp.status_code
            )
        return data

    async def get(self, path: str, params=None) -> Any:
        async with self._client() as client:
            try:
                return await self._send(client, path, params)
            except ShopasourceError as ex:
                # The public key rotates, so a 401 on a borrowed one means it went
                # stale; a configured SHOPASOURCE_API_KEY is never silently replaced.
                if ex.status != 401 or self._configured_key:
                    raise
                self._api_key = None
                return await self._send(client, path, params)


def _client() -> ShopasourceClient:
    return ShopasourceClient(
        os.environ.get("SHOPASOURCE_URL", DEFAULT_URL),
        os.environ.get("SHOPASOURCE_API_KEY") or None,
    )


def _trim_product(item: dict) -> dict:
    product = {k: item.get(k) for k in PRODUCT_FIELDS if item.get(k) not in (None, "")}
    desc = product.get("content_description")
    if isinstance(desc, str) and len(desc) > DESCRIPTION_LIMIT:
        product["content_description"] = desc[:DESCRIPTION_LIMIT].rstrip() + "..."
    return product


def _summarize(result: dict, job_id: str, max_results: int) -> dict:
    data = result.get("data")
    summary: dict[str, Any] = {"job_id": job_id, "status": result.get("status")}
    if isinstance(data, list):
        summary["total_results"] = len(data)
        summary["products"] = [_trim_product(p) for p in data[:max_results]]
    else:
        summary["products"] = []
        if isinstance(data, dict) and data.get("error"):
            summary["message"] = data["error"]
    if result.get("logs"):
        summary["shop_status"] = result["logs"]
    return summary


async def _wait_for_job(
    client: ShopasourceClient, job_id: str, timeout_seconds: float, max_results: int
) -> dict:
    timeout_seconds = max(0.0, min(timeout_seconds, MAX_TIMEOUT_SECONDS))
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_seconds
    while True:
        result = await client.get("/api/get_result", {"job_id": job_id})
        status = result.get("status")
        if status in ("done", "job not found") or loop.time() >= deadline:
            break
        await asyncio.sleep(POLL_INTERVAL_SECONDS)

    summary = _summarize(result, job_id, max_results)
    if status not in ("done", "job not found"):
        summary["note"] = (
            "Some shops are still being scraped. Call get_search_results with this "
            "job_id later for the complete list."
        )
    return summary


@mcp.tool()
async def search_products(
    query: str,
    provider: Optional[str] = None,
    max_results: int = 20,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict:
    """Search online shops for products using a plain-English query.

    The server's LLM works out the keyword, which shops to search, and the sort
    order from the query (e.g. "cheap waterproof hiking boots from target and
    amazon"). Scraping shops can take a minute or more; if it isn't finished within
    timeout_seconds, partial results are returned along with a job_id to pass to
    get_search_results.

    Args:
        query: Free-text description of what to find.
        provider: Optional LLM provider id from list_llm_providers. Use "normal" to
            skip the LLM and search every active shop for the raw query text.
        max_results: Maximum number of products to return.
        timeout_seconds: How long to wait for scraping to finish (max 300).
    """
    client = _client()
    params = {"q": query, "async": 1}
    if provider:
        params["provider"] = provider
    started = await client.get("/api/shop/nl_search", params)
    summary = await _wait_for_job(
        client, started["job_id"], timeout_seconds, max_results
    )
    if started.get("interpreted_query"):
        summary["interpreted_query"] = started["interpreted_query"]
    return summary


@mcp.tool()
async def search_products_by_keyword(
    keyword: str,
    shops: list[str],
    sort: Literal["low_to_high", "high_to_low"] = "low_to_high",
    match_accuracy: int = 8,
    max_results: int = 20,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict:
    """Search specific shops for an exact keyword, without any LLM interpretation.

    Use when you already know which shops to search; shop names must come from
    list_shops (e.g. ["AMAZON", "TARGET"]).

    Args:
        keyword: Search keyword sent to each shop.
        shops: Shop names from list_shops.
        sort: Price sort order of the results.
        match_accuracy: How strictly result titles must match the keyword (higher is
            stricter).
        max_results: Maximum number of products to return.
        timeout_seconds: How long to wait for scraping to finish (max 300).
    """
    if not shops:
        raise ShopasourceError("At least one shop is required; see list_shops.")
    client = _client()
    started = await client.get(
        "/api/shop/search",
        {
            "sk": keyword,
            "shops": ",".join(s.strip().upper() for s in shops),
            "smatch": match_accuracy,
            "shl": "true" if sort == "high_to_low" else "false",
            "slh": "true" if sort == "low_to_high" else "false",
            "async": 1,
        },
    )
    return await _wait_for_job(client, started["job_id"], timeout_seconds, max_results)


@mcp.tool()
async def get_search_results(
    job_id: str, max_results: int = 20, wait_seconds: int = 0
) -> dict:
    """Fetch results for a search job started by search_products or
    search_products_by_keyword.

    Args:
        job_id: The job_id returned by an earlier search.
        max_results: Maximum number of products to return.
        wait_seconds: Optionally keep polling up to this long for the job to finish.
    """
    return await _wait_for_job(_client(), job_id, wait_seconds, max_results)


@mcp.tool()
async def list_shops() -> list[str]:
    """List the shop names that are currently active and searchable."""
    return await _client().get("/api/shops-active.json")


@mcp.tool()
async def list_llm_providers() -> list[dict]:
    """List the LLM providers the shopasource server can use for search_products.

    The "normal" provider is always present and skips the LLM entirely.
    """
    return await _client().get("/api/llm-providers.json")


def main():
    mcp.run()


if __name__ == "__main__":
    main()
