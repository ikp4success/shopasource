import re

from shops.shop_base import ShopBase

PRICE_RE = re.compile(r"\$\s?[\d,]+(?:\.\d+)?")


class Asos(ShopBase):
    name = "ASOS"
    use_browser_fetch = True

    def parse_results(self, response):
        for item in response.css('li[id^="product-"]'):
            item_url = item.css("a ::attr(href)").extract_first()
            item_url = self.prepend_domain(item_url, response.url)
            title = item.css('p[id$="-0"] ::text').extract_first()
            # Sale tiles read "Original price $X current price $Y"; the current
            # price is always the last amount.
            price_label = item.css('p[aria-label*="$"] ::attr(aria-label)').get("")
            prices = PRICE_RE.findall(price_label)
            image_url = item.css("img ::attr(src)").extract_first()
            image_url = self.prepend_domain(image_url, response.url)

            yield self.generate_result_meta(
                shop_link=item_url,
                image_url=image_url,
                shop_name=self.name,
                price=prices[-1] if prices else None,
                title=title,
                searched_keyword=self._search_keyword,
                content_description="",
            )
