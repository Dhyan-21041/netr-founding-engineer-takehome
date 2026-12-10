"""Local checkpoints for one Zepto keyword and delivery context."""
import csv
import fcntl
import io
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NotRequired, TypedDict


class ThrottleState(TypedDict):
    http_status: int
    page: int | None
    observed_at_unix: float
    reported_scope: str
    retry_after_seconds: int | None
    count: int
    retry_at_unix: int


class CollectorState(TypedDict):
    version: int
    locality: str
    keyword: str
    rows: list[dict[str, Any]]
    pages: list[int]
    next_page: int | None
    throttle: ThrottleState | None
    last_429: NotRequired[ThrottleState | None]
    location_identity: NotRequired[str]
    store_context: NotRequired[str]


@contextmanager
def locked_directory(out):
    fd = os.open(out, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Another collector is using this output directory") from exc
        yield
    finally:
        os.close(fd)


def atomic_write(path, content):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='',
                                     dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(name, path)
        finally:
            name.unlink(missing_ok=True)


def next_number(data, seen):
    if data['hasReachedEnd']:
        return None
    page = (data.get('nextPageParams') or {}).get('pageNumber')
    if type(page) is not int or page < 0 or page in seen:
        raise ValueError('Missing, invalid or repeated next page number')
    return page


def new_state(locality, keyword) -> CollectorState:
    return CollectorState(version=1, locality=locality, keyword=keyword, rows=[], pages=[],
                          next_page=0, throttle=None)


def publish(out, state, fields):
    buf = io.StringIO(newline='')
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    writer.writerows(state['rows'])
    status = dict(locality=state['locality'], keyword=state['keyword'],
                  complete=state['next_page'] is None, next_page=state['next_page'],
                  pages=len(state['pages']), rows=len(state['rows']), throttle=state['throttle'],
                  last_429=state.get('last_429'))
    atomic_write(out / 'results.csv', buf.getvalue())
    atomic_write(out / 'status.json', json.dumps(status))


def save(out, state, fields):
    atomic_write(out / 'checkpoint.json', json.dumps(state, ensure_ascii=False))
    publish(out, state, fields)


def restore(out, locality, keyword, fields, extract):
    checkpoint = out / 'checkpoint.json'
    if checkpoint.exists():
        state = json.loads(checkpoint.read_text())
        if state.get('version') != 1 or (state['locality'], state['keyword']) != (locality, keyword):
            raise ValueError('Checkpoint version, locality or keyword mismatch')
        return state

    # Earlier versions wrote a CSV and raw pages but no next-page checkpoint.
    status = json.loads((out / 'status.json').read_text())
    if (status['locality'], status['keyword']) != (locality, keyword):
        raise ValueError('Saved locality or keyword mismatch')
    with (out / 'results.csv').open(newline='') as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != fields:
            raise ValueError('Unexpected legacy CSV header')
        rows = list(reader)
    state = new_state(locality, keyword)
    offset = 0
    files = set(out.glob('page-*.json'))
    while files and state['next_page'] is not None:
        page = state['next_page']
        path = out / f'page-{page:03d}.json'
        if path not in files:
            raise ValueError('Gap in saved page chain')
        files.remove(path)
        data = json.loads(path.read_text())
        timestamp = rows[offset]['crawled_at'] if offset < len(rows) else ''
        batch = extract(data, locality, keyword, timestamp)
        expected = [{k: '' if v is None else str(v) for k, v in row.items()} for row in batch]
        if rows[offset:offset + len(batch)] != expected:
            raise ValueError('Saved CSV disagrees with page ' + str(page))
        offset += len(batch)
        state['pages'].append(page)
        state['next_page'] = next_number(data, state['pages'])
    if (files or offset != len(rows) or status['rows'] != offset
            or status['pages'] != len(state['pages'])
            or status['complete'] != (state['next_page'] is None)):
        raise ValueError('Legacy files disagree with saved status')
    state['rows'] = rows
    return state
