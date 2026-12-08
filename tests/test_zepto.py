import unittest

from app.zepto import extract_page, redact


class ZeptoPageTests(unittest.TestCase):
    def test_extracts_cards_and_explicit_sponsored_tag(self):
        product = {"product": {"name": "Bar", "brand": "Brand"},
                   "productVariant": {"id": "variant"}, "storeId": "store",
                   "discountedSellingPrice": 1250, "outOfStock": False,
                   "availableQuantity": 4,
                   "productCardTags": {"slot2": [{"tagType": "SPONSORED"}]}}
        response = {"pageProductCount": 1, "hasReachedEnd": True, "layout": [
            {"widgetName": "SEARCHED_PRODUCTS_0", "data": {"resolver": {"data": {"items": [{"position": 0, "productResponse": product}]}}}},
            {"widgetName": "ORGANIC_OOS_SEARCH_WIDGET", "data": {"resolver": {"data": {"items": [{"position": 5, "productResponse": product}]}}}}]}
        rows = extract_page(response, "Koramangala (unverified)", "protein bar", "now")
        self.assertEqual((rows[0]["product"], rows[0]["sponsored"], rows[0]["price"]), ("Bar", "yes", "12.50"))
        self.assertEqual(rows[0]["in stock"], "yes")

    def test_rejects_non_product_response(self):
        with self.assertRaises(ValueError):
            extract_page({}, "x", "x", "now")

    def test_redacts_session_and_tracking_fields(self):
        self.assertEqual(redact({"userSessionId": "secret", "nested": {"uclId": "id", "name": "Bar"}}),
                         {"userSessionId": "[redacted]", "nested": {"uclId": "[redacted]", "name": "Bar"}})
