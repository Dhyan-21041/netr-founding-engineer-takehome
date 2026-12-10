import unittest
from app.tracking import classify, validate_config

class ProductTrackingTests(unittest.TestCase):
    def test_first_screen_states(self):
        self.assertEqual(classify('P1', [{'product_id':'P1','in_stock':True}]), 'observed_available')
        self.assertEqual(classify('P1', [{'product_id':'P1','in_stock':False}]), 'observed_out_of_stock')
        self.assertEqual(classify('P1', []), 'not_found_first_screen')
        self.assertEqual(classify('P1', None, 'failed'), 'crawl_failed')
        self.assertEqual(classify('P1', None, 'pending'), 'location_not_measured')
    def test_configuration_rejects_duplicate_products_and_bad_keywords(self):
        with self.assertRaises(ValueError): validate_config({'products':[{'product_id':'P','name':'P','keywords':['x']},{'product_id':'P','name':'P','keywords':['y']}]})
        with self.assertRaises(ValueError): validate_config({'products':[{'product_id':'P','name':'P','keywords':[]}]})

if __name__ == '__main__': unittest.main()
