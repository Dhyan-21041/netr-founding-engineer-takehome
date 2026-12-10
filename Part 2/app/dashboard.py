"""Comparable, deterministic figures for the morning dashboard."""
from collections import defaultdict
from datetime import date, timedelta


from app.analytics import share, comparison as compare_reports, trend as trend_reports, stock_groups


def dashboard(report, day=None, city=None, keyword=None):
    current = report(day, keyword, city)
    if 'error' in current:
        return current
    try:
        selected = date.fromisoformat(current['day'])
    except (TypeError, ValueError):
        return {'error': 'Invalid date.'}
    previous_day = (selected - timedelta(days=1)).isoformat()
    previous = report(previous_day, keyword, city)
    if 'error' in previous:
        previous = {'details': []}
    key = lambda x: (x['store_id'], x['keyword'])
    now_by_key = {key(row): row for row in current['details']}
    before_by_key = {key(row): row for row in previous['details']}
    matched = sorted(now_by_key.keys() & before_by_key.keys())
    now = [now_by_key[k] for k in matched]
    before = [{**before_by_key[k], 'monthly_searches': now_by_key[k]['monthly_searches']} for k in matched]
    comparison = compare_reports(current, {**previous, 'day': previous_day})
    losses = []
    for old, new in zip(before, now):
        delta = new['organic_peakfuel'] - old['organic_peakfuel']
        if delta < 0:
            gains = [(name, count - old['organic_brands'].get(name, 0)) for name, count in new['organic_brands'].items() if name.casefold() != 'peakfuel']
            gains = sorted((item for item in gains if item[1] > 0), key=lambda item: (-item[1], item[0]))
            losses.append({'store': new['store'], 'store_id': new['store_id'], 'city': new['city'],
                           'keyword': new['keyword'], 'monthly_searches': new['monthly_searches'],
                           'previous': old['organic_peakfuel'], 'current': new['organic_peakfuel'],
                           'competitor_gain': {'brand': gains[0][0], 'slots': gains[0][1]} if gains else None,
                           'weighted_change': delta * new['monthly_searches']})
    losses.sort(key=lambda x: (x['weighted_change'], x['keyword'], x['store']))
    brands = defaultdict(lambda: {'organic_weight': 0, 'sponsored_weight': 0})
    totals = {'organic': 0, 'sponsored': 0}
    for row in current['details']:
        for mode in ('organic', 'sponsored'):
            for name, count in row[f'{mode}_brands'].items():
                weight = count * row['monthly_searches']
                totals[mode] += weight
                brands[name][f'{mode}_weight'] += weight
    competitors = []
    for name, value in brands.items():
        if name.casefold() == 'peakfuel':
            continue
        competitors.append({'brand': name, **{mode: round(100 * value[f'{mode}_weight'] / totals[mode], 1)
                            if totals[mode] else None for mode in ('organic', 'sponsored')}})
    competitors.sort(key=lambda x: -(x['organic'] or 0))
    stock = stock_groups(current)
    trend = []
    for n in range(6, -1, -1):
        dt = (selected - timedelta(days=n)).isoformat()
        r = report(dt, keyword, city)
        if 'error' not in r:
            trend.append({'day': dt, 'organic': r['weighted_top8_share_percent']['organic'],
                          'sponsored': r['weighted_top8_share_percent']['sponsored'],
                          'coverage': r['coverage']})
    # The lens includes only validated pairs and keeps slot losses ahead of rank-only drops.
    lens = []
    for old, new in zip(before, now):
        delta = new['organic_peakfuel'] - old['organic_peakfuel']
        old_rank, new_rank = old.get('best_peakfuel_position'), new.get('best_peakfuel_position')
        rank_drop = old_rank is not None and (new_rank is None or new_rank > old_rank)
        if delta < 0 or rank_drop:
            gains = [(name, count - old['organic_brands'].get(name, 0))
                     for name, count in new['organic_brands'].items() if name.casefold() != 'peakfuel']
            gains = sorted((item for item in gains if item[1] > 0), key=lambda item: (-item[1], item[0]))
            lens.append({'kind': 'slot_loss' if delta < 0 else 'ranking_drop',
                         'previous': old, 'current': new,
                         'competitor_gain': {'brand': gains[0][0], 'slots': gains[0][1]} if gains else None,
                         'priority': -delta * new['monthly_searches'] if delta < 0 else new['monthly_searches']})
    lens.sort(key=lambda item: (item['kind'] != 'slot_loss', -item['priority'],
                                item['current']['keyword'], item['current']['store_id']))

    # A seven-day trend requires every date and a fixed validated intersection.
    reports = [current if n == 0 else report((selected - timedelta(days=n)).isoformat(), keyword, city)
               for n in range(6, -1, -1)]
    matched_trend = trend_reports(reports)
    return {'current': current, 'comparison': comparison, 'losses': losses[:10],
            'competitors': competitors, 'stock': stock, 'trend': trend, 'lens': lens, 'matched_trend': matched_trend}
