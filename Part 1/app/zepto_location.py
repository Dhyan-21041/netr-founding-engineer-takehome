"""Look up Zepto address suggestions; this does not select a delivery store."""
import argparse
import json
import math
import re
import subprocess
import sys
from urllib.parse import urlencode

from .zepto import load_headers

AUTOCOMPLETE = 'https://bff-gateway.zepto.com/api/v1/maps/place/autocomplete/'
STORE_HEADERS = {'store_id', 'storeid', 'store_ids', 'store_etas', 'store_serviceability'}
BASE = 'https://bff-gateway.zepto.com'


def request_json(url, headers):
    config = ['url = ' + json.dumps(url), 'compressed', 'max-time = 30',
              'write-out = "\\nSTATUS:%{http_code}"']
    config.extend('header = ' + json.dumps(k + ': ' + v) for k, v in headers)
    result = subprocess.run(['curl', '-q', '--silent', '--show-error', '--config', '-'],
                            input='\n'.join(config), text=True, capture_output=True)
    body, marker, status = result.stdout.rpartition('\nSTATUS:')
    if result.returncode or not marker or status != '200':
        raise RuntimeError(f'Location lookup failed: curl={result.returncode}, HTTP={status or "unknown"}')
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError('Location lookup returned invalid JSON') from exc


def candidates(response):
    if not isinstance(response, dict) or response.get('status') not in ('OK', 'ZERO_RESULTS'):
        raise ValueError('Unexpected location lookup response')
    predictions = response.get('predictions')
    if not isinstance(predictions, list):
        raise ValueError('Location lookup has no prediction list')
    result = []
    for item in predictions:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k] for k in ('description', 'place_id')):
            raise ValueError('Location lookup returned an invalid candidate')
        result.append({'description': item['description'], 'place_id': item['place_id']})
    return result


def autocomplete(headers, address):
    if not address.strip():
        raise ValueError('Address cannot be blank')
    url = AUTOCOMPLETE + '?' + urlencode({'place_name': address.strip()})
    location_headers = [(k, v) for k, v in headers if k.lower() not in STORE_HEADERS]
    return candidates(request_json(url, location_headers))


def choose_candidate(address, options):
    words = set(re.findall(r'[a-z0-9]+', address.lower()))
    matching = [item for item in options
                if words <= set(re.findall(r'[a-z0-9]+', item['description'].lower()))]
    if not matching:
        raise ValueError('No address suggestion matches all input terms; refine the address')
    return min(matching, key=lambda item: (len(item['description']), item['description'], item['place_id']))


def store_headers(headers, response):
    try:
        primary = response['storeServiceableResponse']
        if primary['serviceable'] is not True:
            raise ValueError('Selected location is not serviceable')
        ids = [primary['storeId'], *(primary.get('secondaryStoreIds') or [])]
        if not all(isinstance(x, str) and x for x in ids):
            raise ValueError('Invalid store identifiers')
        info = response['storeServiceableInfo']
        serviceability = info['storeServiceability']
        view = info['storeServiceabilityView']
        etas = {store_id: view[store_id]['etaInMinutes'] for store_id in ids}
        if not isinstance(serviceability, dict) or not isinstance(serviceability.get('data'), dict):
            raise ValueError('Invalid store serviceability')
    except (KeyError, TypeError) as exc:
        raise ValueError('Location response lacks required serving-store data') from exc
    clean = [(k, v) for k, v in headers if k.lower() not in STORE_HEADERS]
    def compact(value):
        return json.dumps(value, separators=(',', ':'))
    return clean + [('store_id', ids[0]), ('storeid', ids[0]), ('store_ids', ','.join(ids)),
                    ('store_etas', compact(etas)), ('store_serviceability', compact(serviceability))]


def resolve_location(headers, address):
    choice = choose_candidate(address, autocomplete(headers, address))
    clean = [(k, v) for k, v in headers if k.lower() not in STORE_HEADERS]
    details_url = BASE + '/api/v1/maps/place/details/?' + urlencode({'place_id': choice['place_id']})
    try:
        result = request_json(details_url, clean)['result']
        point = result['geometry']['location']
        lat, lon = float(point['lat']), float(point['lng'])
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError('Invalid coordinates in place details')
    except (KeyError, TypeError) as exc:
        raise ValueError('Place details lack coordinates') from exc
    query = {'latitude': lat, 'longitude': lon, 'page_type': 'HOME', 'version': 'v2',
             'show_new_eta_banner': 'true', 'page_size': 3, 'enforce_platform_type': 'DESKTOP'}
    response = request_json(BASE + '/lms/api/v2/get_page?' + urlencode(query), clean)
    resolved = {'input': address, 'description': choice['description'], 'place_id': choice['place_id'],
                'latitude': lat, 'longitude': lon}
    return store_headers(headers, response), resolved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', required=True, help='Private captured request headers')
    parser.add_argument('--address', required=True, help='Free-text location and postal code')
    args = parser.parse_args()
    matches = autocomplete(load_headers(args.capture), args.address)
    print(json.dumps(matches, ensure_ascii=False, indent=2))
    print('Suggestions only: store selection and crawl context are not yet resolved.', file=sys.stderr)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)
