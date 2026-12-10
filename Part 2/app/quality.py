"""Reconcile the expected search manifest, stored raw pages and normalized rows."""
import argparse
from contextlib import closing
import json
import sqlite3
from pathlib import Path
from collections import Counter

from app import crawl

FIELDS = ('position', 'product_id', 'title', 'brand', 'price', 'mrp', 'in_stock', 'sponsored')


def check_page(raw, job, stored_rows, total=None, has_next=None):
    """Return a reason if the committed raw response and normalized rows disagree."""
    try:
        response = json.loads(raw)
        crawl.validate(response, *job)
        if type(total) is not int or response['total'] != total:
            return 'saved total differs from response'
        if has_next not in (0, 1) or response['has_next'] != bool(has_next):
            return 'saved continuation flag differs from response'
        actual = [tuple(row[field] for field in FIELDS) for row in response['results']]
        if actual != [tuple(row) for row in stored_rows]:
            return 'normalized rows differ from saved response'
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        return 'invalid saved response: ' + str(exc)
    return None


def assess_search(prefix, pages, rows):
    """Assess first screen separately from the entire validated search chain."""
    first = pages.get((*prefix, 1))
    if not first:
        return {'first_valid': False, 'complete': False, 'empty': False, 'issues': ['first page not scheduled']}
    if first['status'] != 'ok':
        return {'first_valid': False, 'complete': False, 'empty': False, 'issues': ['page 1: ' + (first['error'] or first['status'])]}
    error = check_page(first['raw'], (*prefix, 1), rows.get((*prefix, 1), []), first['total'], first['has_next'])
    if error:
        return {'first_valid': False, 'complete': False, 'empty': False, 'issues': ['page 1: ' + error]}
    total = first['total']
    seen, issues = set(), []
    for number in range(1, max(1, (total + 7) // 8) + 1):
        key = (*prefix, number)
        page = pages.get(key)
        if not page:
            issues.append(f'page {number}: not scheduled')
            continue
        if page['status'] != 'ok':
            issues.append(f"page {number}: {page['error'] or page['status']}")
            continue
        error = check_page(page['raw'], key, rows.get(key, []), page['total'], page['has_next'])
        if error:
            issues.append(f'page {number}: {error}')
        if page['total'] != total:
            issues.append(f'page {number}: total changed')
        ids = [row[1] for row in rows.get(key, [])]
        if seen.intersection(ids):
            issues.append(f'page {number}: duplicate product across pages')
        seen.update(ids)
    return {'first_valid': True, 'complete': not issues, 'empty': total == 0, 'issues': issues}


def assess(path, expected_days=None):
    with closing(sqlite3.connect(path)) as c:
        c.row_factory = sqlite3.Row
        c.execute('BEGIN')
        stores = [r[0] for r in c.execute('SELECT id FROM stores')]
        keywords = [r[0] for r in c.execute('SELECT keyword FROM keywords')]
        saved_days = {r[0] for r in c.execute('SELECT DISTINCT day FROM pages')}
        pages = {}
        for r in c.execute('SELECT * FROM pages'):
            pages[(r['store'],r['keyword'],r['day'],r['page'])] = dict(r)
        rows = {}
        for r in c.execute('SELECT store,keyword,day,page,position,product_id,title,brand,price,mrp,in_stock,sponsored FROM results ORDER BY position'):
            rows.setdefault(tuple(r[:4]), []).append(tuple(r[4:]))
    days = set(expected_days) if expected_days is not None else saved_days
    issues, complete, first_valid, empty = [], 0, 0, 0
    if not stores or not keywords or not days:
        return {'error':'No complete scheduling metadata is present.'}
    for day in sorted(days):
        for store in sorted(stores):
            for keyword in sorted(keywords):
                prefix = (store,keyword,day)
                assessment = assess_search(prefix, pages, rows)
                first_valid += assessment['first_valid']
                empty += assessment['empty']
                search_issues = assessment['issues']
                if search_issues:
                    issues.append({'store':store,'keyword':keyword,'day':day,'issues':search_issues})
                else:
                    complete += 1
    expected = len(stores)*len(keywords)*len(days)
    return {'expected_searches': expected, 'stores': len(stores), 'keywords': len(keywords),
            'scheduled_days': sorted(saved_days), 'expected_days': sorted(days),
            'missing_days': sorted(days - saved_days),
            'valid_first_pages': first_valid, 'valid_empty_searches': empty,
            'complete_searches': complete, 'incomplete_searches': len(issues),
            'page_status': dict(Counter(p['status'] for p in pages.values())), 'issues': issues,
            'limits': ['Store and keyword scope derives from received metadata; upstream metadata omissions cannot be detected from this alone.',
                       'A valid first page can support first-screen analysis even when later pages are incomplete.',
                       'Checks verify saved data consistency, not whether upstream data is factually correct.']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default=crawl.DB)
    parser.add_argument('--summary', action='store_true', help='omit individual search errors')
    parser.add_argument('--full-window', action='store_true', help='check all 14 intended days, including dates with no saved pages')
    args = parser.parse_args()
    if not Path(args.db).is_file():
        print(json.dumps({'error': f'Database not found: {args.db}. Run the crawler first.'}, indent=2))
        raise SystemExit(1)
    result = assess(args.db, expected_days=crawl.DEFAULT_DAYS if args.full_window else None)
    if args.summary: result.pop('issues',None)
    print(json.dumps(result, indent=2))
    if 'error' in result or result.get('incomplete_searches'): raise SystemExit(1)


if __name__ == '__main__':
    main()
