from shops.shop_connect import shop_request


class FakeDriver:
    def __init__(self, fail=False):
        self.fail = fail
        self.visited = []
        self.quit_called = False
        self.page_source = "<html><body>ok</body></html>"
        self.current_url = "https://example.com/final"

    def get(self, url):
        if self.fail:
            raise RuntimeError("firefox crashed")
        self.visited.append(url)

    def quit(self):
        self.quit_called = True


def _use_firefox(monkeypatch, driver):
    monkeypatch.setattr(shop_request.config, "BROWSER_FETCH_ENGINE", "Firefox")
    monkeypatch.setattr(shop_request, "BROWSER_SETTLE_SECONDS", 0)
    monkeypatch.setattr(shop_request, "_firefox_driver", driver)


def test_firefox_engine_returns_page(monkeypatch):
    driver = FakeDriver()
    _use_firefox(monkeypatch, driver)

    resp = shop_request.browser_fetch("https://example.com/s?k=leather wallet")

    assert driver.visited == ["https://example.com/s?k=leather%20wallet"]
    assert resp.status == 200
    assert resp.url == "https://example.com/final"
    assert b"ok" in resp.body


def test_firefox_failure_resets_driver(monkeypatch):
    driver = FakeDriver(fail=True)
    _use_firefox(monkeypatch, driver)

    assert shop_request.browser_fetch("https://example.com/") is None
    assert driver.quit_called
    assert shop_request._firefox_driver is None


def test_chrome_is_default(monkeypatch):
    monkeypatch.setattr(shop_request.config, "BROWSER_FETCH_ENGINE", "chrome")
    assert not shop_request._use_firefox()
