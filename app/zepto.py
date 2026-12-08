"""Experimental direct Zepto search collector; requires a user-supplied request capture."""
import argparse
import csv
import datetime
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ENDPOINT = "https://bff-gateway.zepto.com/user-search-service/api/v3/search"
FIELDS = ["locality", "keyword", "position", "product", "brand", "sponsored", "price", "in stock", "units available", "store_id", "crawled_at"]


def redact(value):
    sensitive = ("session", "cookie", "token", "secret", "signature", "deviceid", "device_id", "userid", "user_id", "ucl", "tracking", "requestid", "request_id")
    if isinstance(value, dict):
        return {k: "[redacted]" if any(s in k.lower() for s in sensitive) else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def extract_page(response, locality, keyword, crawled_at):
    count, end, layout = response.get("pageProductCount"), response.get("hasReachedEnd"), response.get("layout")
    if not isinstance(count, int) or not isinstance(end, bool) or not isinstance(layout, list):
        raise ValueError("Response lacks expected pagination or layout")
    rows = []
    for widget in layout:
        if not str(widget.get("widgetName", "")).startswith("SEARCHED_PRODUCTS_"):
            continue
        items = (widget.get("data") or {}).get("resolver") or {}
        items = (items.get("data") or {}).get("items") or []
        for item in items:
            product = item.get("productResponse")
            if not isinstance(product, dict):
                continue
            p = product.get("product", {})
            tags = product.get("productCardTags")
            sponsored = ""
            if isinstance(tags, dict):
                sponsored = "yes" if any(t.get("tagType") == "SPONSORED" for v in tags.values() if isinstance(v, list) for t in v if isinstance(t, dict)) else "no"
            out = product.get("outOfStock")
            price = product.get("discountedSellingPrice")
            rows.append({"locality": locality, "keyword": keyword, "position": item.get("position", ""),
                         "product": p.get("name", ""), "brand": p.get("brand", ""), "sponsored": sponsored,
                         "price": format(Decimal(str(price)) / 100, ".2f") if isinstance(price, (int, float)) else "",
                         "in stock": ("no" if out else "yes") if isinstance(out, bool) else "",
                         "units available": product.get("availableQuantity", ""), "store_id": product.get("storeId", ""), "crawled_at": crawled_at})
    if len(rows) != count:
        raise ValueError(f"Expected {count} product cards, found {len(rows)}")
    return rows


def load_headers(path):
    lines = Path(path).read_text().splitlines()
    if len(lines) < 54 or lines[1].strip() != ENDPOINT:
        raise ValueError("Expected a captured v3 search request")
    start = next((i for i, s in enumerate(lines) if s.strip().lower() == ':authority'), None)
    if start is None:
        raise ValueError("Request header section not found")
    headers = []
    for i in range(start, len(lines) - 1, 2):
        k, v = lines[i].strip(), lines[i + 1].strip()
        if not k.startswith(':') and k.lower() not in ('host', 'content-length'):
            headers.append((k, v))
    return headers


def fetch(headers, keyword, page):
    body = {"query": keyword, "pageNumber": page, "mode": "SHOW_ALL_RESULTS"}
    config = ['url = ' + json.dumps(ENDPOINT), 'compressed', 'max-time = 30', 'request = POST',
              'write-out = "\\nSTATUS:%{http_code}"', 'data = ' + json.dumps(json.dumps(body))]
    config.extend('header = ' + json.dumps(k + ': ' + v) for k, v in headers)
    result = subprocess.run(['curl', '--silent', '--show-error', '--config', '-'], input='\n'.join(config), text=True, capture_output=True)
    body_text, marker, status = result.stdout.rpartition('\nSTATUS:')
    if result.returncode or not marker or status != '200':
        raise RuntimeError(f"Request failed: curl={result.returncode}, HTTP={status or 'unknown'}")
    try:
        return json.loads(body_text)
    except json.JSONDecodeError as exc:
        raise RuntimeError("HTTP 200 returned invalid JSON") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', required=True, help='Path to private captured request headers')
    parser.add_argument('--locality', required=True, help='Location label; state if not verified')
    parser.add_argument('--keyword', required=True)
    parser.add_argument('--out', required=True, help='Output directory; use a new directory per run')
    parser.add_argument('--max-pages', type=int, default=30)
    parser.add_argument('--delay', type=float, default=3.0, help='Seconds between page requests')
    args = parser.parse_args()
    if args.max_pages < 1:
        parser.error('--max-pages must be positive')
    if args.delay < 1:
        parser.error('--delay must be at least one second')
    headers = load_headers(args.capture)
    out = Path(args.out)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.chmod(out, 0o700)
    rows, pages, next_page, completed = [], set(), 0, False
    try:
        while len(pages) < args.max_pages:
            if next_page in pages:
                raise ValueError('Pagination repeated a page')
            data = fetch(headers, args.keyword, next_page)
            timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
            page_rows = extract_page(data, args.locality, args.keyword, timestamp)
            raw_path = out / f'page-{next_page:03d}.json'
            raw_path.write_text(json.dumps(redact(data), ensure_ascii=False))
            os.chmod(raw_path, 0o600)
            rows.extend(page_rows)
            pages.add(next_page)
            print(f'page={next_page} products={len(page_rows)} end={data["hasReachedEnd"]}', flush=True)
            if data['hasReachedEnd']:
                completed = True
                break
            params = data.get('nextPageParams') or {}
            next_page = params.get('pageNumber')
            if not isinstance(next_page, int) or next_page in pages:
                raise ValueError('Missing or repeated next page number')
            time.sleep(args.delay)
    finally:
        csv_path = out / 'results.csv'
        with csv_path.open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        os.chmod(csv_path, 0o600)
        (out / 'status.json').write_text(json.dumps({'complete': completed, 'pages': len(pages), 'rows': len(rows), 'locality': args.locality, 'keyword': args.keyword}))
    if not completed:
        raise RuntimeError('Crawl incomplete: page limit reached')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)
