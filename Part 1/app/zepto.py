"""Experimental direct Zepto search collector; requires a user-supplied request capture."""

import argparse
import datetime
from decimal import Decimal
import json
from email.utils import parsedate_to_datetime
import hashlib
import math
import os
import random
import tempfile
from pathlib import Path
import subprocess
import sys
import time

if __package__:
    from .zepto_recovery import (
        ThrottleState,
        atomic_write,
        locked_directory,
        new_state,
        next_number,
        publish,
        restore,
        save,
    )
else:
    from zepto_recovery import (
        ThrottleState,
        atomic_write,
        locked_directory,
        new_state,
        next_number,
        publish,
        restore,
        save,
    )

ENDPOINT = "https://bff-gateway.zepto.com/user-search-service/api/v3/search"
FIELDS = [
    "locality",
    "keyword",
    "position",
    "product",
    "brand",
    "sponsored",
    "price",
    "in stock",
    "units available",
    "store_id",
    "crawled_at",
]


def redact(value):
    sensitive = (
        "session",
        "cookie",
        "token",
        "secret",
        "signature",
        "deviceid",
        "device_id",
        "userid",
        "user_id",
        "ucl",
        "tracking",
        "requestid",
        "request_id",
    )
    if isinstance(value, dict):
        return {
            k: "[redacted]" if any(s in k.lower() for s in sensitive) else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def extract_page(response, locality, keyword, crawled_at):
    count, end, layout = (
        response.get("pageProductCount"),
        response.get("hasReachedEnd"),
        response.get("layout"),
    )
    if (
        not isinstance(count, int)
        or not isinstance(end, bool)
        or not isinstance(layout, list)
    ):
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
                sponsored = (
                    "yes"
                    if any(
                        t.get("tagType") == "SPONSORED"
                        for v in tags.values()
                        if isinstance(v, list)
                        for t in v
                        if isinstance(t, dict)
                    )
                    else "no"
                )
            out = product.get("outOfStock")
            price = product.get("discountedSellingPrice")
            rows.append(
                {
                    "locality": locality,
                    "keyword": keyword,
                    "position": item.get("position", ""),
                    "product": p.get("name", ""),
                    "brand": p.get("brand", ""),
                    "sponsored": sponsored,
                    "price": format(Decimal(str(price)) / 100, ".2f")
                    if isinstance(price, (int, float))
                    else "",
                    "in stock": ("no" if out else "yes")
                    if isinstance(out, bool)
                    else "",
                    "units available": product.get("availableQuantity", ""),
                    "store_id": product.get("storeId", ""),
                    "crawled_at": crawled_at,
                }
            )
    if len(rows) != count:
        raise ValueError(f"Expected {count} product cards, found {len(rows)}")
    return rows


def load_headers(path):
    lines = Path(path).read_text().splitlines()
    if not (len(lines) >= 54 and lines[1].strip() == ENDPOINT):
        headers = []
        seen = set()
        for line in lines:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            name, separator, value = line.partition(":")
            name, value = name.strip(), value.strip()
            if not separator or not name or any(c.isspace() for c in name):
                raise ValueError("Invalid header template line")
            if name.lower() in seen:
                raise ValueError("Duplicate header in template")
            seen.add(name.lower())
            if value and name.lower() not in ("host", "content-length"):
                headers.append((name, value))
        if not any(name.lower() in ("store_id", "storeid") for name, _ in headers):
            raise ValueError("Fill in store_id or storeid in the header template")
        return headers
    start = next(
        (i for i, s in enumerate(lines) if s.strip().lower() == ":authority"), None
    )
    if start is None:
        raise ValueError("Request header section not found")
    headers = []
    for i in range(start, len(lines) - 1, 2):
        k, v = lines[i].strip(), lines[i + 1].strip()
        if not k.startswith(":") and k.lower() not in ("host", "content-length"):
            headers.append((k, v))
    return headers


class RateLimited(RuntimeError):
    def __init__(self, retry_after=None, scope=None):
        super().__init__("HTTP 429")
        self.retry_after = retry_after
        self.scope = scope


class Unauthorized(RuntimeError):
    pass


def throttle_info(headers):
    # curl can receive multiple header blocks (e.g. CONNECT or HTTP 100).
    blocks = headers.replace("\r\n", "\n").strip().split("\n\n")
    fields = {}
    for line in blocks[-1].splitlines()[1:]:
        key, _, value = line.partition(":")
        fields[key.lower()] = value.strip()
    scope = fields.get("x-ratelimit-scope", "").lower()
    return RateLimited(
        fields.get("retry-after"),
        scope if scope in {"ip", "account", "session", "user", "global"} else None,
    )


def retry_seconds(value, now):
    if not value:
        return None
    try:
        if value.isascii() and value.isdecimal():
            return int(value)
        target = parsedate_to_datetime(value)
        if target.tzinfo is None:
            return None
        return max(0, math.ceil(target.timestamp() - now))
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def fetch(headers, keyword, page):
    body = {"query": keyword, "pageNumber": page, "mode": "SHOW_ALL_RESULTS"}
    config = [
        "url = " + json.dumps(ENDPOINT),
        "compressed",
        "max-time = 30",
        "request = POST",
        'write-out = "\\nSTATUS:%{http_code}"',
        "data = " + json.dumps(json.dumps(body)),
    ]
    config.extend("header = " + json.dumps(k + ": " + v) for k, v in headers)
    with tempfile.NamedTemporaryFile() as response_headers:
        result = subprocess.run(
            [
                "curl",
                "-q",
                "--silent",
                "--show-error",
                "--dump-header",
                response_headers.name,
                "--config",
                "-",
            ],
            input="\n".join(config),
            text=True,
            capture_output=True,
        )
        body_text, marker, status = result.stdout.rpartition("\nSTATUS:")
        if marker and status == "429":
            raise throttle_info(response_headers.read().decode("latin-1"))
        if marker and status == "401":
            raise Unauthorized("HTTP 401; checkpoint saved")
    if result.returncode or not marker or status != "200":
        raise RuntimeError(
            f"Request failed: curl={result.returncode}, HTTP={status or 'unknown'}"
        )
    try:
        return json.loads(body_text)
    except json.JSONDecodeError as exc:
        raise RuntimeError("HTTP 200 returned invalid JSON") from exc


def collect(args, out, headers=None):
    rate_path = out.parent / ".zepto-rate-state.json"
    rate = json.loads(rate_path.read_text()) if rate_path.exists() else {}

    state = (
        restore(out, args.locality, args.keyword, FIELDS, extract_page)
        if args.resume
        else new_state(args.locality, args.keyword)
    )
    location_identity = getattr(args, "location_identity", None)
    if args.resume and state.get("location_identity") != location_identity:
        raise ValueError("Resolved location changed; start a new run")
    if location_identity:
        state["location_identity"] = location_identity
    if args.resume:
        publish(out, state, FIELDS)
    if state["next_page"] is None:
        return
    throttle = state["throttle"]
    if throttle and time.time() < throttle["retry_at_unix"]:
        raise RuntimeError("Cooldown active; see retry_at_unix in status.json")
    if headers is None:
        headers = load_headers(args.capture)
    stores = sorted(
        (k.lower(), v)
        for k, v in headers
        if k.lower() in {"store_id", "storeid", "store_ids"}
    )
    context = hashlib.sha256(json.dumps(stores).encode()).hexdigest()
    if state.get("store_context", context) != context:
        raise ValueError("Captured store context changed; start a new run")
    state["store_context"] = context
    save(out, state, FIELDS)
    retries = 0
    waf_refresh_used = False
    while len(state["pages"]) < args.max_pages:
        wait = rate.get("next_request_at", 0) - time.time()
        if wait > 0:
            print(f"Waiting {wait:.1f}s before next request", flush=True)
            time.sleep(wait)
        page = state["next_page"]
        rate["next_request_at"] = time.time() + random.uniform(
            args.delay, args.delay * 1.5
        )
        atomic_write(rate_path, json.dumps(rate))
        try:
            data = fetch(headers, args.keyword, page)
        except Unauthorized:
            if not getattr(args, "refresh_waf", False) or waf_refresh_used:
                raise
            from .zepto_capsolver import refresh_waf_cookie
            waf_refresh_used = True
            print("HTTP 401; requesting one CapSolver WAF-token refresh", flush=True)
            headers = refresh_waf_cookie(headers, os.environ.get("CAPSOLVER_API_KEY", ""))
            continue
        except RateLimited as exc:
            now = time.time()
            count = 1 + (state["throttle"] or {}).get("count", 0)
            advised = retry_seconds(exc.retry_after, now)
            fallback = 60 * 2 ** min(count - 1, 6)
            delay = (
                advised
                if advised is not None
                else fallback + random.uniform(0, fallback / 4)
            )
            current_throttle = ThrottleState(
                http_status=429,
                page=page,
                observed_at_unix=now,
                reported_scope=exc.scope or "unknown",
                retry_after_seconds=advised,
                count=count,
                retry_at_unix=math.ceil(now) + max(1, math.ceil(delay)),
            )
            state["throttle"] = current_throttle
            rate["next_request_at"] = max(
                rate.get("next_request_at", 0), current_throttle["retry_at_unix"]
            )
            atomic_write(rate_path, json.dumps(rate))
            state["last_429"] = state["throttle"]
            save(out, state, FIELDS)
            if retries >= args.retry_429:
                raise RuntimeError(
                    "HTTP 429; checkpoint saved. See status.json for cooldown."
                ) from exc
            retries += 1
            print(
                f"HTTP 429; waiting before retry {retries}/{args.retry_429}", flush=True
            )
            continue
        rate["next_request_at"] = time.time() + random.uniform(
            args.delay, args.delay * 1.5
        )
        atomic_write(rate_path, json.dumps(rate))
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        batch = extract_page(data, args.locality, args.keyword, timestamp)
        pages = [*state["pages"], page]
        following = next_number(data, pages)
        atomic_write(
            out / f"page-{page:03d}.json", json.dumps(redact(data), ensure_ascii=False)
        )
        state["rows"] = [*state["rows"], *batch]
        state["pages"] = pages
        state["next_page"] = following
        state["throttle"] = None
        retries = 0
        save(out, state, FIELDS)
        print(f"page={page} products={len(batch)} end={following is None}", flush=True)
        if following is None:
            return
    raise RuntimeError("Crawl incomplete: page limit reached")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--capture", required=True, help="Path to private captured request headers"
    )
    parser.add_argument(
        "--locality", help="Location label; defaults to --address if provided"
    )
    parser.add_argument(
        "--address", help="Resolve a free-text address and derive serving-store headers"
    )
    parser.add_argument("--keyword", required=True)
    parser.add_argument(
        "--out", required=True, help="Output directory; use a new directory per run"
    )
    parser.add_argument("--max-pages", type=int, default=1000)
    parser.add_argument(
        "--delay",
        type=float,
        default=10.0,
        help="Minimum seconds between requests (maximum is 1.5 times this value)",
    )
    parser.add_argument(
        "--retry-429",
        type=int,
        default=2,
        help="Maximum automatic retries per page after a 429",
    )
    parser.add_argument(
        "--resume", action="store_true", help="Continue an existing output directory"
    )
    parser.add_argument(
        "--refresh-waf", action="store_true",
        help="On one search HTTP 401, create one paid CapSolver WAF task",
    )
    args = parser.parse_args()
    if args.refresh_waf and not __package__:
        parser.error("--refresh-waf requires python3 -m app.zepto")
    if args.refresh_waf and not os.environ.get("CAPSOLVER_API_KEY"):
        parser.error("--refresh-waf requires CAPSOLVER_API_KEY")
    if not args.locality and not args.address:
        parser.error("provide --locality or --address")
    if not args.locality:
        args.locality = args.address
    if args.retry_429 < 0:
        parser.error("--retry-429 must be nonnegative")
    if args.max_pages < 1:
        parser.error("--max-pages must be positive")
    if not math.isfinite(args.delay) or args.delay < 1:
        parser.error("--delay must be at least one second")
    out = Path(args.out)
    headers = None if args.resume and not args.address else load_headers(args.capture)
    resolved = None
    if args.address:
        if not __package__:
            raise ValueError(
                "Address resolution requires running as python3 -m app.zepto"
            )
        from .zepto_location import resolve_location

        headers, resolved = resolve_location(headers, args.address)
        args.location_identity = hashlib.sha256(
            json.dumps(resolved, sort_keys=True).encode()
        ).hexdigest()
        print(f"Resolved address: {resolved['description']}", flush=True)
    if not args.resume:
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
    with locked_directory(out.parent):
        with locked_directory(out):
            if resolved is not None and not args.resume:
                atomic_write(
                    out / "location.json", json.dumps(resolved, ensure_ascii=False)
                )
            collect(args, out, headers)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
