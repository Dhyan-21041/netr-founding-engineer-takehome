"""First-screen observations for explicitly configured product-keyword pairs."""
import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / 'config' / 'tracked_products.json'


def validate_config(config):
    if not isinstance(config, dict) or not isinstance(config.get('products'), list):
        raise ValueError('Tracking configuration must contain a products list')
    seen = set()
    for item in config['products']:
        if not isinstance(item, dict):
            raise ValueError('Each tracked product must be an object')
        product_id, name, keywords = item.get('product_id'), item.get('name'), item.get('keywords')
        if not isinstance(product_id, str) or not product_id.strip() or product_id in seen:
            raise ValueError('Tracked product IDs must be unique non-empty strings')
        if not isinstance(name, str) or not name.strip():
            raise ValueError('Each tracked product requires a name')
        if not isinstance(keywords, list) or not keywords or any(not isinstance(k, str) or not k.strip() for k in keywords) or len(set(keywords)) != len(keywords):
            raise ValueError('Each tracked product requires unique non-empty keywords')
        if type(item.get('active', True)) is not bool:
            raise ValueError('active must be a boolean')
        seen.add(product_id)
    return config['products']


def load_config(path=CONFIG):
    with open(path, encoding='utf-8') as source:
        return validate_config(json.load(source))


def classify(product_id, rows, status=None):
    if rows is None:
        return 'location_not_measured' if status in ('pending', 'not scheduled') else 'crawl_failed'
    for row in rows:
        if row['product_id'] == product_id:
            return 'observed_available' if row['in_stock'] else 'observed_out_of_stock'
    return 'not_found_first_screen'
