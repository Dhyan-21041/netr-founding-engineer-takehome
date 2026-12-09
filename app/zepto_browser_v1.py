"""Capture a fresh browser search context, then collect v1 pages directly."""
import argparse
import datetime
import hashlib
import json
import math
import random
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .zepto import FIELDS, RateLimited, extract_page, redact, retry_seconds, throttle_info
from .zepto_recovery import atomic_write, locked_directory, new_state, next_number, publish, restore, save

SEARCH_PATH = '/search-federator-service/api/v1/search'
SEARCH_HOST = 'bff-gateway.zepto.com'


class BrowserRateLimited(RuntimeError):
    def __init__(self, retry_after=None):
        super().__init__('Browser received HTTP 429; stop and retry after cooldown')
        self.retry_after = retry_after


class UnexpectedResponse(RuntimeError):
    def __init__(self, message, data):
        super().__init__(message)
        self.data = data


def page_url(original, params):
    parts = urlsplit(original)
    if parts.scheme != 'https' or parts.hostname != SEARCH_HOST or parts.path != SEARCH_PATH:
        raise ValueError('Unexpected v1 search endpoint')
    replacements = {str(k): str(v) for k, v in params.items()}
    pairs = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        pairs.append((key, replacements.pop(key, value)))
    pairs.extend(replacements.items())
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), ''))


def store_fingerprint(headers):
    stores = sorted((k.lower(), v) for k, v in headers.items()
                    if k.lower() in {'store_id', 'storeid', 'store_ids'})
    if not any(k in {'store_id', 'storeid'} and v for k, v in stores):
        raise ValueError('Browser search request has no store context')
    return hashlib.sha256(json.dumps(stores).encode()).hexdigest()


def choose_description(descriptions):
    candidates = [value.strip() for value in descriptions if value.strip()]
    if not candidates:
        raise ValueError('No matching browser address suggestion')
    return min(candidates, key=lambda value: (len(value), value))


def is_search_grid(data):
    if not isinstance(data, dict) or not isinstance(data.get('layout'), list):
        return False
    return any(isinstance(widget, dict) and
               (str(widget.get('widgetName', '')).startswith('SEARCHED_PRODUCTS_') or
                widget.get('widgetName') == 'SEARCH_TITLE_WIDGET')
               for widget in data['layout'])


def capture_browser(address, keyword, executable=None, expected_address=None):
    limited = []
    try:
        from playwright.sync_api import sync_playwright, Error
    except ImportError as exc:
        raise RuntimeError('Install Playwright to use the browser v1 collector') from exc
    words = re.findall(r'[a-z0-9]+', address.lower())
    if not words:
        raise ValueError('Address cannot be blank')
    pattern = re.compile(''.join(r'(?=.*\b' + re.escape(word) + r'\b)' for word in words) + r'.+', re.I)
    try:
        with sync_playwright() as playwright:
            options = {'headless': False}
            if executable:
                options['executable_path'] = executable
            browser = playwright.chromium.launch(**options)
            try:
                context = browser.new_context()
                page = context.new_page()
                captured, observations = [], []

                def record(response):
                    parts = urlsplit(response.url)
                    if response.status == 429 and parts.hostname and parts.hostname.endswith('zepto.com'):
                        limited.append(response.headers.get('retry-after'))
                    if parts.hostname != SEARCH_HOST or parts.path != SEARCH_PATH:
                        return
                    query = dict(parse_qsl(parts.query))
                    if response.request.method != 'OPTIONS':
                        observations.append((response.request.method, response.status,
                                             query.get('query', '').casefold() == keyword.casefold(),
                                             query.get('pageNumber') == '0'))
                    if (response.request.method == 'GET' and response.status == 200
                            and query.get('query', '').casefold() == keyword.casefold()
                            and query.get('pageNumber') == '0'):
                        try:
                            data = response.json()
                            if is_search_grid(data):
                                captured.append((response.url, response.request.all_headers(), data))
                        except (Error, ValueError):
                            pass

                page.on('response', record)
                page.goto('https://www.zepto.com/', wait_until='domcontentloaded', timeout=45000)
                page.get_by_role('button', name='Select Location').wait_for(timeout=20000)
                if limited:
                    raise BrowserRateLimited(limited[-1])
                page.get_by_role('button', name='Select Location').click()
                page.get_by_placeholder('Search a new address').fill(expected_address or address)
                candidates = page.get_by_text(pattern)
                candidates.first.wait_for(timeout=15000)
                if expected_address:
                    page.get_by_text(expected_address, exact=True).first.wait_for(timeout=15000)
                    selected = expected_address
                else:
                    page.wait_for_timeout(1000)
                    selected = choose_description(candidates.all_text_contents())
                page.get_by_text(selected, exact=True).first.click()
                page.wait_for_timeout(1500)
                if limited:
                    raise BrowserRateLimited(limited[-1])
                page.get_by_role('link', name='Search for products').click(timeout=10000)
                box = page.get_by_role('combobox', name='Search')
                box.fill(keyword)
                page.wait_for_timeout(1500)
                if limited:
                    raise BrowserRateLimited(limited[-1])
                box.press('Enter')
                for _ in range(20):
                    if captured or limited:
                        break
                    page.wait_for_timeout(1000)
                if limited:
                    raise BrowserRateLimited(limited[-1])
                if not captured:
                    raise RuntimeError('Browser did not return the requested v1 search page; '
                                       f'observed (method, status, query match, page zero): {observations}')
                url, headers, data = captured[0]
                return url, headers, data, selected
            finally:
                browser.close()
    except Error as exc:
        if limited:
            raise BrowserRateLimited(limited[-1]) from exc
        raise RuntimeError('Browser could not complete the anonymous location/search flow') from exc


def request_page(url, headers):
    import tempfile
    config = ['url = ' + json.dumps(url), 'compressed', 'max-time = 30',
              'write-out = "\\nSTATUS:%{http_code}"']
    config.extend('header = ' + json.dumps(k + ': ' + v) for k, v in headers.items()
                  if not k.startswith(':') and k.lower() not in {'host', 'content-length', 'accept-encoding'})
    with tempfile.NamedTemporaryFile() as response_headers:
        result = subprocess.run(['curl', '-q', '--silent', '--show-error', '--dump-header',
                                 response_headers.name, '--config', '-'], input='\n'.join(config),
                                capture_output=True, text=True)
        body, marker, status = result.stdout.rpartition('\nSTATUS:')
        raw_headers = response_headers.read().decode('latin-1')
        if marker and status == '429':
            raise throttle_info(raw_headers)
    if result.returncode or not marker or status != '200':
        if marker and status == '299':
            fields = {}
            for line in raw_headers.replace('\r\n', '\n').split('\n'):
                key, separator, value = line.partition(':')
                if separator:
                    fields[key.strip().lower()] = value.strip().lower()
            action = fields.get('x-amzn-waf-action', '')
            if action not in {'challenge', 'captcha'}:
                action = 'not reported'
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    expected = ('layout', 'pageProductCount', 'hasReachedEnd', 'nextPageParams', 'error', 'message', 'code')
                    present = [key for key in expected if key in parsed]
                    shape = 'JSON fields=' + ','.join(present)
                    message = parsed.get('message')
                    if isinstance(message, str):
                        normalized = message.lower()
                        markers = [word for word in ('rate', 'limit', 'throttl', 'session',
                                                     'expired', 'token', 'auth', 'blocked', 'retry')
                                   if word in normalized]
                        shape += '; message markers=' + (','.join(markers) or 'none')
                else:
                    shape = 'JSON value'
            except ValueError:
                shape = 'non-JSON response'
            raise UnexpectedResponse(f'v1 request failed: HTTP=299, WAF action={action}, body={shape}',
                                     parsed if 'parsed' in locals() else None)
        raise RuntimeError(f'v1 request failed: curl={result.returncode}, HTTP={status or "unknown"}')
    try:
        return json.loads(body)
    except ValueError as exc:
        raise RuntimeError('v1 endpoint returned invalid JSON') from exc


def accept_page(out, state, data, page):
    timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        widgets = data.get('layout') if isinstance(data, dict) else None
        if isinstance(widgets, list) and any(
            isinstance(widget, dict) and str(widget.get('widgetName', '')).startswith('AUTO_SUGGEST_SEARCH')
            for widget in widgets
        ):
            raise ValueError('Autocomplete response is not a product page')
        normalized = data
        if (isinstance(data, dict) and widgets is None and data.get('pageProductCount') == 0
                and type(data.get('currentPage')) is int and data['currentPage'] == page):
            normalized = {**data, 'layout': []}
        rows = extract_page(normalized, state['locality'], state['keyword'], timestamp)
    except (ValueError, TypeError, KeyError):
        atomic_write(out / f'unexpected-page-{page:03d}.json',
                     json.dumps(redact(data), ensure_ascii=False))
        raise ValueError('Unexpected search response; checkpoint preserved and diagnostic saved') from None
    pages = [*state['pages'], page]
    following = next_number(data, pages)
    atomic_write(out / f'page-{page:03d}.json', json.dumps(redact(data), ensure_ascii=False))
    state['rows'] = [*state['rows'], *rows]
    state['pages'] = pages
    state['next_page'] = following
    state['v1_params'] = data.get('nextPageParams') if following is not None else None
    save(out, state, FIELDS)
    print(f'page={page} products={len(rows)} end={following is None}', flush=True)


def collect(args, out):
    state = restore(out, args.address, args.keyword, FIELDS, extract_page) if args.resume else new_state(args.address, args.keyword)
    if args.resume:
        publish(out, state, FIELDS)
    if state['next_page'] is None:
        return
    save(out, state, FIELDS)
    rate_path = out.parent / '.zepto-rate-state.json'
    rate = json.loads(rate_path.read_text()) if rate_path.exists() else {}
    if rate.get('next_request_at', 0) > time.time():
        raise RuntimeError('Shared request cooldown active; try again later')
    reference_path = getattr(args, 'reference_checkpoint', None)
    reference = json.loads(Path(reference_path).read_text()) if reference_path else {}
    if reference_path and (reference.get('locality') != args.address or
                      not reference.get('selected_address') or not reference.get('store_context')):
        raise ValueError('Reference checkpoint lacks the requested location or store context')
    for field in ('selected_address', 'store_context'):
        if state.get(field) and reference.get(field) and state[field] != reference[field]:
            raise ValueError('Checkpoint does not match the reference location and store')
    expected_address = state.get('selected_address') or reference.get('selected_address')
    try:
        url, headers, first, selected = capture_browser(
            args.address, args.keyword, args.browser_executable, expected_address)
    except BrowserRateLimited as exc:
        now = time.time()
        delay = retry_seconds(exc.retry_after, now)
        rate['next_request_at'] = now + max(1, delay if delay is not None else 75)
        atomic_write(rate_path, json.dumps(rate))
        raise
    rate['next_request_at'] = time.time() + random.uniform(args.delay, args.delay * 1.5)
    atomic_write(rate_path, json.dumps(rate))
    fingerprint = store_fingerprint(headers)
    if (state.get('selected_address', selected) != selected or
            reference.get('selected_address', selected) != selected):
        raise ValueError('Browser address suggestion changed; start a new run')
    if (state.get('store_context', fingerprint) != fingerprint or
            reference.get('store_context', fingerprint) != fingerprint):
        raise ValueError('Browser store context changed; start a new run')
    state['store_context'], state['selected_address'] = fingerprint, selected
    print('Selected address:', selected, flush=True)
    atomic_write(out / 'location.json', json.dumps({'input': args.address, 'selected': selected}, ensure_ascii=False))
    if not state['pages']:
        accept_page(out, state, first, 0)
    elif not isinstance(state.get('v1_params'), dict):
        raise ValueError('Checkpoint lacks v1 continuation parameters')
    while state['next_page'] is not None and len(state['pages']) < args.max_pages:
        wait = max(0, rate.get('next_request_at', 0) - time.time(), random.uniform(args.delay, args.delay * 1.5))
        print(f'Waiting {wait:.1f}s before next request', flush=True)
        time.sleep(wait)
        current = state['next_page']
        try:
            data = request_page(page_url(url, state['v1_params']), headers)
        except UnexpectedResponse as exc:
            if exc.data is not None:
                atomic_write(out / f'unexpected-http-page-{current:03d}.json',
                             json.dumps(redact(exc.data), ensure_ascii=False))
            raise
        except RateLimited as exc:
            now = time.time()
            delay = retry_seconds(exc.retry_after, now)
            rate['next_request_at'] = now + max(1, delay if delay is not None else 75)
            atomic_write(rate_path, json.dumps(rate))
            raise RuntimeError('HTTP 429; checkpoint saved, shared cooldown recorded') from exc
        rate['next_request_at'] = time.time() + random.uniform(args.delay, args.delay * 1.5)
        atomic_write(rate_path, json.dumps(rate))
        accept_page(out, state, data, current)
    if state['next_page'] is not None:
        raise RuntimeError('Crawl incomplete: page limit reached')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--address', required=True)
    parser.add_argument('--keyword', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--browser-executable')
    parser.add_argument('--reference-checkpoint', help='Require the address and stores from another v1 checkpoint')
    parser.add_argument('--max-pages', type=int, default=1000)
    parser.add_argument('--delay', type=float, default=10)
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    if args.max_pages < 1 or not math.isfinite(args.delay) or args.delay < 1:
        parser.error('max-pages must be positive and delay must be at least one second')
    out = Path(args.out)
    if not args.resume:
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
    with locked_directory(out.parent), locked_directory(out):
        collect(args, out)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        print('Error:', exc)
        raise SystemExit(1)
