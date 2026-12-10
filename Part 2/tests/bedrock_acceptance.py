"""Opt-in Bedrock check. Run from Part 2 with PYTHONPATH=. python3 tests/bedrock_acceptance.py.

Questions and a small synthetic scope go to the configured provider. Figures are
hand-calculated from the fixture below. No provider is called by unittest discovery.
"""

import argparse
import json
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app import analytics, assistant, crawl
from app.config import load_local_env
from app.db_access import connect_read_only

CONTEXT = {'day': '2026-11-02', 'city': 'Bengaluru', 'keyword': 'protein bar'}


@dataclass(frozen=True)
class Case:
    name: str
    question: str
    outcome: str
    scope: tuple = ()
    inputs: tuple = ()
    percent: float | None = None
    store: str | None = None


CASES = (
    Case('paid_slots', 'Of the paid placements on the dashboard date, what share belonged to Peakfuel?',
         'calculated', ('status', 'sponsored', '2026-11-02', 'Bengaluru', 'protein bar'),
         (100, 100), 100.0, 'B1'),
    Case('relative_organic', 'What share of the unpaid slots did we own one day before the dashboard date?',
         'calculated', ('status', 'organic', '2026-11-01', 'Bengaluru', 'protein bar'),
         (200, 200), 100.0, 'B1'),
    Case('explicit_override', 'How much of the first screen did we occupy for peanut butter in Pune on 2026-11-02?',
         'calculated', ('status', 'overall', '2026-11-02', 'Pune', 'peanut butter'),
         (50, 150), 33.3, 'P1'),
    Case('outside_window', 'What was our share of first-screen slots on 2026-10-31?',
         'unavailable', ('status', 'overall', '2026-10-31', 'Bengaluru', 'protein bar')),
    Case('unknown_city', 'Show our first-screen share for protein bar in Nagpur.',
         'needs_clarification'),
    Case('mixed_checkout', 'Give me our search visibility and the total shoppers paid at checkout for Peakfuel.',
         'unsupported'),
)


def seed_database(path):
    with patch.object(crawl, 'DB', str(path)):
        crawl.setup()
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executemany('INSERT INTO stores VALUES(?,?,?,?,?)',
                         [('B1', 'B Store', 'Bengaluru', 0, 0), ('P1', 'P Store', 'Pune', 0, 0)])
        conn.executemany('INSERT INTO keywords VALUES(?,?)', [('protein bar', 100), ('peanut butter', 50)])
        for store, keyword, day, slots in (
            ('B1', 'protein bar', '2026-11-01',
             [('Peakfuel', False), ('Peakfuel', False), ('Other', True), ('Other', True)]),
            ('B1', 'protein bar', '2026-11-02',
             [('Peakfuel', False), ('Other', False), ('Other', False), ('Peakfuel', True)]),
            ('P1', 'peanut butter', '2026-11-02',
             [('Other', False), ('Peakfuel', True), ('Other', True)]),
        ):
            rows = [
                dict(position=i, product_id=f'item-{i}', title=f'Item {i}', brand=brand,
                     price=10, mrp=10, in_stock=True, sponsored=sponsored)
                for i, (brand, sponsored) in enumerate(slots, 1)
            ]
            raw = dict(store_id=store, keyword=keyword, day=day, page=1,
                       total=len(rows), has_next=False, results=rows)
            conn.execute('INSERT INTO pages(store,keyword,day,page,status,total,has_next,raw) '
                         'VALUES(?,?,?,1,\'ok\',?,0,?)', (store, keyword, day, len(rows), json.dumps(raw)))
            conn.executemany('INSERT INTO results VALUES(?,?,?,1,?,?,?,?,?,?,?,?)', [
                (store, keyword, day, row['position'], row['product_id'], row['title'], row['brand'],
                 row['price'], row['mrp'], int(row['in_stock']), int(row['sponsored']))
                for row in rows
            ])


def score(case, result, provider_error=None):
    """Report which checks failed. A matching scope alone cannot pass."""
    answer = result.get('answer', '')
    scope = result.get('scope') or {}
    evidence = result.get('evidence')
    if provider_error:
        return 'provider_error', [provider_error]
    if case.outcome in ('unsupported', 'needs_clarification'):
        if case.outcome == 'unsupported':
            accepted = answer.startswith('I cannot answer all parts')
        else:
            accepted = answer.startswith('Please clarify') or (
                answer.startswith('The requested city') and 'clarify' in answer
            )
        return case.outcome, [] if accepted and evidence is None and not scope else [f'expected {case.outcome} without a figure or scope']

    operation, metric, day, city, keyword = case.scope
    errors = []
    expected_scope = dict(operation=operation, metric=metric, start=day, end=day, city=city, keyword=keyword)
    actual_scope = {name: scope.get(name) for name in expected_scope}
    if actual_scope != expected_scope:
        errors.append(f'expected scope {expected_scope}, got {actual_scope}')
    if case.outcome == 'unavailable':
        if not evidence or evidence.get('missing_dates') != [day] or 'values' in evidence or 'unavailable' not in answer:
            errors.append('expected the unavailable date and no calculated values')
        return case.outcome, errors

    evidence = evidence or {}
    if (evidence.get('values', {}).get(metric) != case.percent
            or answer != f'{metric.title()} first-screen share: {case.percent:.1f}%.'):
        errors.append(f'expected {case.percent:.1f}% in the answer and calculated values')
    numerator, denominator = case.inputs
    if evidence.get('inputs', {}).get(metric) != {'peakfuel': numerator, 'all': denominator}:
        errors.append(f'expected calculation inputs {numerator}/{denominator}')
    search_evidence = evidence.get('searches')
    rows = search_evidence if isinstance(search_evidence, list) else []
    searches = [(row.get('store_id'), row.get('keyword')) for row in rows]
    if searches != [(case.store, keyword)]:
        errors.append(f'expected evidence for {case.store}/{keyword}, got {searches}')
    else:
        weight = rows[0]['monthly_searches']
        slots = [slot for slot in rows[0]['first_screen']
                 if metric == 'overall' or slot['sponsored'] == (metric == 'sponsored')]
        weighted_peakfuel = weight * sum(slot['brand'] == 'Peakfuel' for slot in slots)
        if (weighted_peakfuel, weight * len(slots)) != case.inputs:
            errors.append('underlying first-screen listings do not reproduce the expected weighted counts')
    coverage = evidence.get('coverage', {})
    if (coverage.get('measured'), coverage.get('expected')) != (1, 1):
        errors.append('expected one validated search out of one')
    return case.outcome, errors


def run_case(case, path):
    provider_error = None

    def interpret(instruction, request):
        nonlocal provider_error
        try:
            return assistant.model_json('bedrock', instruction, request)
        except assistant.ProviderError as exc:
            provider_error = str(exc)
            raise

    with closing(connect_read_only(path)) as conn:
        conn.execute('BEGIN')

        def report(day, keyword, city):
            return analytics.report(path, day, keyword, city, config_loader=list, connection=conn)

        result = assistant.answer(case.question, path, report, CONTEXT, interpreter=interpret, provider='bedrock')
    category, errors = score(case, result, provider_error)
    coverage = (result.get('evidence') or {}).get('coverage', {})
    return {'case': case.name, 'question': case.question, 'expected_outcome': case.outcome,
            'category': category if not errors or provider_error else 'acceptance_failure',
            'passed': not errors, 'answer': result.get('answer'), 'scope': result.get('scope'),
            'inputs': (result.get('evidence') or {}).get('inputs'),
            'coverage': {key: coverage.get(key) for key in ('measured', 'expected')},
            'errors': errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='write a JSON summary')
    args = parser.parse_args()
    load_local_env()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'acceptance.sqlite3'
        seed_database(path)
        results = [run_case(case, path) for case in CASES]
    passed = sum(result['passed'] for result in results)
    output = {'created_utc': datetime.now(timezone.utc).isoformat(), 'provider': 'bedrock',
              'passed': passed, 'total': len(results), 'results': results}
    if args.output:
        args.output.write_text(json.dumps(output, indent=2) + '\n')
    print(f'{passed}/{len(results)} acceptance cases passed')
    for result in results:
        details = ' | '.join(result['errors']) if result['errors'] else result['answer']
        print(f"{result['case']} [{result['category']}] {details}")
    return int(passed != len(results))


if __name__ == '__main__':
    raise SystemExit(main())
