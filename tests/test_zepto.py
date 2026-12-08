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


class ThrottleTests(unittest.TestCase):
    def test_reads_only_final_response_and_known_scope(self):
        from app.zepto import throttle_info
        error = throttle_info('HTTP/1.1 200 Connection established\r\nX-RateLimit-Scope: ip\r\n\r\n'
                              'HTTP/2 429\r\nRetry-After: 123\r\nX-RateLimit-Scope: account\r\n\r\n')
        self.assertEqual((error.retry_after, error.scope), ('123', 'account'))
        self.assertIsNone(throttle_info('HTTP/2 429\r\nX-RateLimit-Scope: private-id').scope)

    def test_retry_after_http_date_and_invalid_value(self):
        from app.zepto import retry_seconds
        self.assertEqual(retry_seconds('Thu, 01 Jan 1970 00:02:00 GMT', 10), 110)
        self.assertIsNone(retry_seconds('unspecified', 10))


class HeaderTemplateTests(unittest.TestCase):
    def test_reads_template_and_preserves_colons_in_values(self):
        import tempfile
        from pathlib import Path
        from app.zepto import load_headers

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'capture'
            path.write_text('# comment\nStore_id: store\nCookie: x=a:b\nSession_id: \n')
            self.assertEqual(load_headers(path), [('Store_id', 'store'), ('Cookie', 'x=a:b')])

    def test_empty_template_cannot_be_used_for_a_request(self):
        import tempfile
        from pathlib import Path
        from app.zepto import load_headers

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'capture'
            path.write_text('# comment\nStore_id:\nCookie:\n')
            with self.assertRaises(ValueError):
                load_headers(path)
