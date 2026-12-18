import pytest

from shops.shop_util.extra_function import generate_result_meta


@pytest.mark.parametrize(
    "price, expected",
    [
        ("$1,699", "1699.0"),
        ("$1,699.50", "1699.5"),
        ("$12,345.99", "12345.99"),
        ("$45.00", "45.0"),
        ("$7", "7.0"),
        ("$19.99 - $29.99", "19.99"),
    ],
)
def test_numeric_price(price, expected):
    meta = generate_result_meta(
        shop_link="https://example.com/p/1",
        searched_keyword="wallet",
        image_url="https://example.com/i.jpg",
        shop_name="TEST",
        price=price,
        title="Leather wallet",
        content_description="",
    )
    assert meta["wallet"]["numeric_price"] == expected


@pytest.mark.parametrize(
    "price, expected",
    [
        ("$15.0", "$15.00"),
        ("42.5", "$42.50"),
        ("$7", "$7.00"),
        ("$19.999", "$20.00"),
        ("$19.99 - $29.99", "$19.99 - $29.99"),
    ],
)
def test_display_price_has_two_decimals(price, expected):
    meta = generate_result_meta(
        shop_link="https://example.com/p/1",
        searched_keyword="wallet",
        image_url="https://example.com/i.jpg",
        shop_name="TEST",
        price=price,
        title="Leather wallet",
        content_description="",
    )
    assert meta["wallet"]["price"] == expected
