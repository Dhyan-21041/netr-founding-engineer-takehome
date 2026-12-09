"""Optional, bounded CapSolver WAF-token refresh for an existing session."""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API = 'https://api.capsolver.com/'
WEBSITE = 'https://www.zepto.com/'


def post_json(endpoint, payload):
    request = Request(API + endpoint, data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urlopen(request, timeout=20) as response:
            data = json.load(response)
    except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
        raise RuntimeError('CapSolver request failed') from exc
    if not isinstance(data, dict) or data.get('errorId') != 0:
        raise RuntimeError('CapSolver returned an error; no token was accepted')
    return data


def replace_waf_cookie(headers, token):
    if not isinstance(token, str) or not token or any(c in token for c in ';\r\n'):
        raise ValueError('CapSolver returned an invalid WAF token')
    result = []
    found = False
    for name, value in headers:
        if name.lower() == 'cookie':
            parts = [part.strip() for part in value.split(';') if part.strip()]
            parts = [part for part in parts if part.partition('=')[0].strip().lower() != 'aws-waf-token']
            result.append((name, '; '.join([*parts, 'aws-waf-token=' + token])))
            found = True
        else:
            result.append((name, value))
    if not found:
        result.append(('Cookie', 'aws-waf-token=' + token))
    return result


def refresh_waf_cookie(headers, api_key, *, timeout=90, interval=5):
    if not api_key:
        raise ValueError('CAPSOLVER_API_KEY must be set for WAF refresh')
    created = post_json('createTask', {'clientKey': api_key, 'task': {
        'type': 'AntiAwsWafTaskProxyLess', 'websiteURL': WEBSITE}})
    task_id = created.get('taskId')
    if not isinstance(task_id, str) or not task_id:
        raise RuntimeError('CapSolver did not return a task ID')
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(min(interval, max(0, deadline - time.monotonic())))
        if time.monotonic() >= deadline:
            break
        result = post_json('getTaskResult', {'clientKey': api_key, 'taskId': task_id})
        status = result.get('status')
        if status == 'ready':
            solution = result.get('solution')
            if not isinstance(solution, dict):
                raise RuntimeError('CapSolver returned no solution')
            return replace_waf_cookie(headers, solution.get('cookie'))
        if status != 'processing':
            raise RuntimeError('CapSolver task failed or returned an unexpected status')
    raise RuntimeError('CapSolver task timed out')
