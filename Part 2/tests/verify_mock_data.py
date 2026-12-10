"""Optional independent check against the supplied synthetic mock's generator."""
import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quickshelf_mock as mock


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default='data/quickshelf.sqlite3')
    args = parser.parse_args()
    checked = 0
    mismatches = []
    with closing(sqlite3.connect(args.db)) as conn:
        for store, keyword, day, page, raw in conn.execute("SELECT store,keyword,day,page,raw FROM pages WHERE status='ok'"):
            expected = mock.serp(store, keyword, day)[(page-1)*8:page*8]
            if json.loads(raw)['results'] != expected:
                mismatches.append((store, keyword, day, page))
            checked += 1
        integrity = conn.execute('PRAGMA integrity_check').fetchone()[0]
    print(f'Accepted pages checked: {checked}; mismatches: {len(mismatches)}; SQLite integrity: {integrity}')
    if mismatches:
        print('First mismatches:', mismatches[:10])
    if not checked or mismatches or integrity != 'ok':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
