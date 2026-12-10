"""Validated dashboard reports and a deliberately bounded free-text grammar."""
import re
from contextlib import closing

from app import assistant

PERIODS = {'selected_day', 'yesterday', 'this_week', 'last_week', 'last_seven_days'}
LABELS = {'status': 'Visibility', 'comparison': 'Compare days', 'trend': 'Trend',
          'stock': 'First-screen stock', 'coverage': 'Coverage', 'overview': 'Overview'}
CLASSIFIER_INSTRUCTION = """Classify a dashboard question. You are a label selector.
Return exactly one JSON object with a single property named operation.
Allowed values:
status = share on one date
comparison = change between two dates
trend = series across several dates
coverage = whether searches were measured
stock = observed out-of-stock listings
overview = broad performance summary
clarify = unclear, mixed, or outside these reports
Output format example: {"operation":"coverage"}
Use the label appropriate to the question. Return JSON only. Never write a report,
answer the question, invent figures, or include markdown, prose, or extra keys."""
PERIOD_WORDS = {'today': 'selected_day', 'yesterday': 'yesterday', 'this week': 'this_week',
                'last week': 'last_week', 'last seven days': 'last_seven_days'}
REPORT = re.compile(
    r'(?:(?:show|report|what is|what was) )?(?:(?:me|our|the) )*'
    r'(?:(overall|organic|sponsored|paid|unpaid) )?'
    r'(visibility|first[- ]screen share|slot share|visibility trend|coverage|stock|overview|compare days)'
)


def known_choice(value, choices):
    return next((choice for choice in choices if choice.casefold() == value), None)


def parse(text, cities, keywords):
    query = ' '.join(text.casefold().strip(' ?.').split())
    period = 'selected_day'
    for words, kind in PERIOD_WORDS.items():
        if query.endswith(' ' + words):
            query = query[:-len(words)-1]
            period = kind
            break
    if query.startswith('how did we do') and period != 'selected_day':
        query = re.sub(r'^how did we do(?= on | for |$)(?: on )?', lambda m: 'overview for ' if m.group().endswith(' on ') else 'overview', query)
    main, has_city, city = query.partition(' in ')
    main, has_keyword, keyword = main.partition(' for ')
    match = REPORT.fullmatch(main)
    if not match:
        return None
    filters = {}
    for field, specified, value, choices in (
        ('city', has_city, city, cities), ('keyword', has_keyword, keyword, keywords)
    ):
        if specified:
            choice = known_choice(value, choices)
            if not choice:
                raise ValueError(f'Please clarify the requested {field} using the dashboard selector.')
            filters[field] = choice
    metric, measure = match.groups()
    operation = {'overview': 'overview', 'compare days': 'comparison', 'coverage': 'coverage', 'stock': 'stock', 'visibility trend': 'trend'}.get(measure, 'status')
    if metric and operation in ('stock', 'coverage'):
        raise ValueError('Please clarify whether you want visibility, stock, or coverage.')
    return {'operation': operation, 'metric': {'paid': 'sponsored', 'unpaid': 'organic'}.get(metric, metric or 'overall'),
            'period': period}, filters


def answer(question, db, report, context, provider, guided=None):
    with closing(assistant.connect_read_only(db)) as conn:
        days = [r[0] for r in conn.execute('SELECT DISTINCT day FROM pages')]
        cities = [r[0] for r in conn.execute('SELECT DISTINCT city FROM stores')]
        keywords = [r[0] for r in conn.execute('SELECT keyword FROM keywords')]
    filters = {}
    try:
        if guided is None:
            if assistant.UNSUPPORTED_METRIC.search(question):
                return {'answer': assistant.UNSUPPORTED, 'evidence': None}
            parsed = parse(question, cities, keywords)
            if parsed is None:
                assistant.check_explicit_scope(question, question.casefold(), cities, keywords)
                if provider in assistant.PROVIDERS:
                    return assistant.answer(question, db, report, context, provider=provider, propose_only=True)
                return {'answer': 'Please rephrase your question or select a model to interpret it.', 'evidence': None}
            guided, filters = parsed
            context = {**context, **filters}
        if isinstance(guided, dict) and set(guided) == {'operation', 'metric', 'period', 'city', 'keyword'}:
            if not all(isinstance(guided.get(key), dict) for key in ('period', 'city', 'keyword')):
                raise ValueError('Please clarify the requested scope.')
            return assistant.execute_plan(guided, context, days, cities, keywords, report)
        if not isinstance(guided, dict) or set(guided) != {'operation','metric','period'}:
            raise ValueError('Please choose a report, metric and period.')
        op, metric, period = (guided[key] for key in ('operation','metric','period'))
        if op not in LABELS or metric not in assistant.METRICS or period not in PERIODS:
            raise ValueError('Please choose a supported report, metric and period.')
        if op in ('stock', 'coverage') and metric != 'overall':
            raise ValueError('Please select overall for stock or coverage.')
        intent = dict(operation=op, metric=metric, period={'kind': period},
                      city={'mode':'inherit'}, keyword={'mode':'inherit'})
        result = assistant.execute_plan(intent, context, days, cities, keywords, report)
        result['scope']['metric_source'] = 'guided selection or explicit query default'
        if filters:
            result['scope']['filter_sources'].update({field:'specific' for field in filters})
        result.pop('notice', None)
        return result
    except (TypeError, ValueError) as error:
        return {'answer': str(error) if isinstance(error, ValueError) else 'Please clarify the report scope.', 'evidence': None}
