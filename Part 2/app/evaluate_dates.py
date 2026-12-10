"""Repeatable live evaluation of date interpretation; runs only when invoked.

Usage: python3 -m app.evaluate_dates --output evaluations/baseline.json
The configured provider receives the synthetic questions and dashboard context.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

from app import assistant, server
from app.config import load_local_env


# Expected dates are hand-specified, not calculated with the application resolver.
CASES = [
    ('week', 'How did we do on protein bar this week?', '2026-11-14', 'overview', '2026-11-09', '2026-11-14'),
    ('week_mid', 'Give me the overview for this week.', '2026-11-11', 'overview', '2026-11-09', '2026-11-11'),
    ('last_week', 'Show our visibility trend last week.', '2026-11-14', 'trend', '2026-11-02', '2026-11-08'),
    ('seven_days', 'Show our visibility trend over the last seven days.', '2026-11-14', 'trend', '2026-11-08', '2026-11-14'),
    ('yesterday', 'What was our first-screen visibility yesterday?', '2026-11-14', 'status', '2026-11-13', '2026-11-13'),
    ('selected', 'What was our first-screen visibility on the selected day?', '2026-11-14', 'status', '2026-11-14', '2026-11-14'),
    ('explicit', 'Show our visibility trend from 2026-11-10 to 2026-11-12.', '2026-11-14', 'trend', '2026-11-10', '2026-11-12'),
    ('comparison', 'Compare our first-screen visibility to the previous day.', '2026-11-14', 'comparison', '2026-11-13', '2026-11-14'),
]


def evaluate(case, attempt, provider, prompt_override=None):
    name, question, anchor, operation, start, end = case
    captured = {}

    def interpret(instruction, request):
        instruction = prompt_override if prompt_override is not None else instruction
        captured['prompt_sha256'] = hashlib.sha256(instruction.encode()).hexdigest()
        plan = assistant.model_json(provider, instruction, request)
        captured['plan'] = plan
        return plan

    context = {'day': anchor, 'city': 'Bengaluru', 'keyword': 'protein bar'}
    with server.analytical_snapshot() as report:
        result = assistant.answer(question, server.DB, report, context, interpret, provider)
    scope = result.get('scope') or {}
    expected = {'operation': operation, 'start': start, 'end': end,
                'city': 'Bengaluru', 'keyword': 'protein bar'}
    actual = {field: scope.get(field) for field in expected}
    return {'case': name, 'attempt': attempt, 'question': question, 'anchor': anchor,
            'expected': expected, 'actual': actual, 'correct': actual == expected,
            'plan': captured.get('plan'), 'prompt_sha256': captured.get('prompt_sha256'),
            'outcome': result.get('answer') if not scope else ('data unavailable' if 'error' in result.get('evidence', {}) else 'calculated')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--provider', default='bedrock', choices=sorted(assistant.PROVIDERS))
    parser.add_argument('--repeats', type=int, default=2, choices=range(1, 11))
    parser.add_argument('--instruction-file', help='Use a saved prompt instead of the current application prompt')
    args = parser.parse_args()
    load_local_env()
    prompt = Path(args.instruction_file).read_text() if args.instruction_file else None
    jobs = [(case, n, args.provider, prompt) for case in CASES for n in range(1, args.repeats + 1)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda job: evaluate(*job), jobs))
    output = {'created_utc': datetime.now(timezone.utc).isoformat(), 'provider': args.provider,
              'model': os.getenv('BEDROCK_MODEL_ID') if args.provider == 'bedrock' else None,
              'repeats': args.repeats, 'correct': sum(r['correct'] for r in results),
              'total': len(results), 'results': results}
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, indent=2) + '\n')
    print(f"{output['correct']}/{output['total']} correct; results: {path}")
    for result in results:
        if not result['correct']:
            print(f"{result['case']} #{result['attempt']}: expected {result['expected']}; got {result['actual']}; {result['outcome']}")


if __name__ == '__main__':
    main()
