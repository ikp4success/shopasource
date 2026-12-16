from w3lib.html import remove_tags

from shops.shop_base import ShopBase


class Spiritualgangster(ShopBase):
    name = "SPIRITUALGANGSTER"

    def parse_results(self, response):
        # The storefront renders search results client-side, so the search page
        # HTML has no products. Shopify's predictive-search JSON (what that
        # client-side code calls) has them, capped at 10 per request.
        products = (
            self.safe_grab(
                self.safe_json(response.text),
                ["resources", "results", "products"],
            )
            or []
        )
        for item in products:
            price = self.safe_grab(item, ["price"])
            yield self.generate_result_meta(
                shop_link=self.prepend_domain(
                    self.safe_grab(item, ["url"]), "https://spiritualgangster.com"
                ),
                image_url=self.safe_grab(item, ["image"]),
                shop_name=self.name,
                price=f"${price}" if price else None,
                title=self.safe_grab(item, ["title"]),
                searched_keyword=self._search_keyword,
                content_description=" ".join(
                    remove_tags(self.safe_grab(item, ["body"]) or "").split()
                ),
            )
