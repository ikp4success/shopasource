from shops.shop_base import ShopBase


class Poshmark(ShopBase):
    name = "POSHMARK"

    def parse_results(self, response):
        # Every field the result needs is on the search tile, so there's no need to
        # request each listing page.
        for item in response.css(".tile-grid-redesign__media--wrapper"):
            item_url = self.prepend_domain(
                item.css("a.tile__covershot ::attr(href)").extract_first(),
                response.url,
            )
            # Only the first row of tiles has a real src; the rest are lazy-loaded.
            image_url = (
                item.css("img ::attr(src)").extract_first()
                or item.css("img ::attr(data-src)").extract_first()
            )
            title = self.extract_items(
                item.css(".tile-grid-redesign__title ::text").extract()
            )
            price = item.css(
                ".tile-grid-redesign__price-current ::text"
            ).extract_first()
            size = item.css(".tile-grid-redesign__size ::text").extract_first()
            yield self.generate_result_meta(
                shop_link=item_url,
                image_url=image_url,
                shop_name=self.name,
                price=price.strip() if price else price,
                title=title,
                searched_keyword=self._search_keyword,
                content_description=f"Size {size.strip()}" if size else "",
            )
