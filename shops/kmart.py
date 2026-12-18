import json
import re

from shops.shop_base import ShopBase

PRICE_RE = re.compile(r"\$\s?[\d,]+(?:\.\d+)?(?:\s*-\s*\$\s?[\d,]+(?:\.\d+)?)?")


def _product_images(response):
    """Map product URL -> image URL from the page's JSON-LD product list.

    Cards below the fold lazy-load their image, so their <img> has no src in the
    fetched page; the JSON-LD has every product's image regardless.
    """
    images = {}

    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            if node.get("@type") == "Product" and node.get("url"):
                image = node.get("image")
                if isinstance(image, list):
                    image = image[0] if image else None
                if image:
                    images[node["url"].split("?")[0]] = image
            for value in node.values():
                walk(value)

    for script in response.css('script[type="application/ld+json"]::text').getall():
        try:
            walk(json.loads(script))
        except ValueError:
            continue
    return images


class Kmart(ShopBase):
    name = "KMART"
    use_browser_fetch = True

    def parse_results(self, response):
        images = _product_images(response)
        for item in response.css("app-product-card"):
            item_url = item.css('a[href*="/p-"] ::attr(href)').extract_first()
            item_url = self.prepend_domain(item_url, response.url)
            title = item.css(".img-fluid-product ::attr(alt)").extract_first()
            image_url = item.css(".img-fluid-product ::attr(src)").extract_first()
            if not image_url and item_url:
                image_url = images.get(item_url.split("?")[0])

            # The current price is the price-block text outside <del>; <del> holds
            # the struck-through original price of sale items.
            price_text = " ".join(
                item.xpath(
                    './/*[contains(@class, "price-block")]'
                    "//text()[not(ancestor::del)]"
                ).getall()
            )
            price = PRICE_RE.search(price_text)

            yield self.generate_result_meta(
                shop_link=item_url,
                image_url=image_url,
                shop_name=self.name,
                price=price.group(0) if price else None,
                title=title,
                searched_keyword=self._search_keyword,
                content_description="",
            )
