from shops.shop_base import ShopBase

_IMAGE_URL = "https://jcpenney.scene7.com/is/image/JCPenney/{image_id}?wid=350&hei=350"


class Jcpenney(ShopBase):
    name = "JCPENNEY"

    def parse_results(self, response):
        # The search API returns everything the result needs, so there's no need to
        # request each product page (whose markup also churns far more often).
        products = (
            self.safe_grab(
                self.safe_json(response.text),
                ["organicZoneInfo", "products"],
            )
            or []
        )
        for item in products:
            price = self.safe_grab(item, ["currentMin"])
            image_id = self.safe_grab(item, ["imagesInfo", "thumbnailImageId"])
            yield self.generate_result_meta(
                shop_link=self.prepend_domain(
                    self.safe_grab(item, ["pdpUrl"]), "https://www.jcpenney.com"
                ),
                image_url=_IMAGE_URL.format(image_id=image_id) if image_id else None,
                shop_name=self.name,
                price=f"${price:.2f}" if isinstance(price, (int, float)) else None,
                title=self.safe_grab(item, ["name"]),
                searched_keyword=self._search_keyword,
                content_description=", ".join(
                    self.safe_grab(item, ["bulletedCopyAttrs"]) or []
                ),
            )
