import importlib.util
import os

import httpx
import pytest

# mcp/ is deliberately not a package (an __init__.py there would shadow the `mcp`
# SDK it imports), so load server.py by path.
_SERVER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp", "server.py"
)
_spec = importlib.util.spec_from_file_location("shopasource_mcp_server", _SERVER_PATH)
server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(server)

PRODUCT = {
    "title": "Trail Boot",
    "price": "$49.99",
    "numeric_price": 49.99,
    "shop_name": "TARGET",
    "shop_link": "https://example.com/boot",
    "image_url": "",
    "content_description": "x" * 500,
    "searched_keyword": "boots",
}


class FakeApi:
    def __init__(self, results, public_keys=("pubkey",)):
        self.results = list(results)
        self.public_keys = list(public_keys)
        self.valid_key = self.public_keys[0]
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/api/public_api_key":
            self.valid_key = self.public_keys.pop(0)
            return httpx.Response(200, json={"public_api_key": self.valid_key})
        if request.headers.get("x-api-key") != self.valid_key:
            return httpx.Response(
                401, json={"error": "You have failed authentication!"}
            )
        if path == "/api/shop/nl_search":
            return httpx.Response(
                201, json={"job_id": "job-1", "interpreted_query": {"sk": "boots"}}
            )
        if path == "/api/shop/search":
            return httpx.Response(201, json={"job_id": "job-2"})
        if path == "/api/get_result":
            return httpx.Response(200, json=self.results.pop(0))
        if path == "/api/shops-active.json":
            return httpx.Response(200, json=["AMAZON", "TARGET"])
        return httpx.Response(404, json={"error": "not found"})


@pytest.fixture
def fake_api(monkeypatch):
    def install(results=(), api_key=None, public_keys=("pubkey",)):
        api = FakeApi(results, public_keys)
        client = server.ShopasourceClient(
            "http://shop.test", api_key, transport=httpx.MockTransport(api.handler)
        )
        monkeypatch.setattr(server, "_client", lambda: client)
        monkeypatch.setattr(server, "POLL_INTERVAL_SECONDS", 0)
        return api

    return install


@pytest.mark.asyncio
async def test_search_products_polls_until_done(fake_api):
    api = fake_api(
        [
            {"status": "in_progress", "data": [], "logs": {"TARGET": "started"}},
            {"status": "done", "data": [PRODUCT], "logs": {"TARGET": "done"}},
        ]
    )
    result = await server.search_products("cheap boots", provider="normal")

    assert result["status"] == "done"
    assert result["job_id"] == "job-1"
    assert result["interpreted_query"] == {"sk": "boots"}
    assert result["total_results"] == 1
    product = result["products"][0]
    assert "image_url" not in product and "searched_keyword" not in product
    assert len(product["content_description"]) <= server.DESCRIPTION_LIMIT + 3
    nl_request = api.requests[1]
    assert nl_request.url.params["provider"] == "normal"


@pytest.mark.asyncio
async def test_search_returns_job_id_on_timeout(fake_api):
    fake_api([{"status": "in_progress", "data": [PRODUCT], "logs": {}}])
    result = await server.search_products("boots", timeout_seconds=0)

    assert result["status"] == "in_progress"
    assert result["job_id"] == "job-1"
    assert "get_search_results" in result["note"]


@pytest.mark.asyncio
async def test_keyword_search_builds_params(fake_api):
    api = fake_api([{"status": "done", "data": {"error": "Sorry, no products found"}}])
    result = await server.search_products_by_keyword(
        "wallet", ["amazon", " target"], sort="high_to_low"
    )

    assert result["products"] == []
    assert result["message"] == "Sorry, no products found"
    params = api.requests[1].url.params
    assert params["shops"] == "AMAZON,TARGET"
    assert params["shl"] == "true" and params["slh"] == "false"


@pytest.mark.asyncio
async def test_configured_key_skips_public_key(fake_api):
    api = fake_api(api_key="secret", public_keys=("secret",))

    assert await server.list_shops() == ["AMAZON", "TARGET"]
    assert all(r.url.path != "/api/public_api_key" for r in api.requests)


@pytest.mark.asyncio
async def test_rotated_public_key_is_refetched(fake_api):
    api = fake_api(public_keys=("old", "new"))
    client = server._client()
    await client.get("/api/shops-active.json")
    # Server rotates its public key out from under the cached one.
    api.valid_key = "new"

    assert await client.get("/api/shops-active.json") == ["AMAZON", "TARGET"]
    assert client._api_key == "new"


@pytest.mark.asyncio
async def test_api_error_message_is_surfaced(fake_api):
    fake_api()
    with pytest.raises(server.ShopasourceError, match="not found"):
        await server._client().get("/api/nope")
