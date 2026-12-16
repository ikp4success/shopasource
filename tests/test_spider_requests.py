import ast
import pathlib

SHOPS_DIR = pathlib.Path(__file__).resolve().parent.parent / "shops"


def _yields_get_request_generator(tree):
    # ShopBase.get_request is a generator (it may fetch through requests/a browser
    # and yield parsed items instead of a scrapy.Request), so a plain `yield` hands
    # Scrapy the generator object itself: the request is never sent and the feed
    # exporter crashes on it as an "item". Spiders must use `yield from`.
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Yield)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr == "get_request"
            and isinstance(node.value.func.value, ast.Name)
            and node.value.func.value.id == "self"
        ):
            yield node.lineno


def test_spiders_yield_from_get_request():
    offenders = [
        f"{path.relative_to(SHOPS_DIR.parent)}:{line}"
        for path in sorted(SHOPS_DIR.rglob("*.py"))
        for line in _yields_get_request_generator(ast.parse(path.read_text()))
    ]
    assert not offenders, "use `yield from self.get_request(...)`: " + ", ".join(
        offenders
    )
