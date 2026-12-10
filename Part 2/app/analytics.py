"""Shared deterministic reporting and analytical operations."""
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from app.quality import assess_search, FIELDS
from app.tracking import classify, load_config

def report(db_path, day=None, keyword=None, city=None, config_loader=load_config, connection=None):
    if connection is not None:
        return _report(connection, day, keyword, city, config_loader)
    with closing(sqlite3.connect(db_path)) as c:
        c.execute('BEGIN')
        return _report(c, day, keyword, city, config_loader)


def _report(c, day, keyword, city, config_loader):
    c.row_factory = sqlite3.Row
    days=[r[0] for r in c.execute('SELECT DISTINCT day FROM pages ORDER BY day')]
    if not days:
        return {'error':'No crawl has been started. Run the crawler first.'}
    day=day or days[-1]
    if day not in days:
        return {'error':'The requested date is not present in the scheduled page records.'}
    clauses=['1=1']; params=[day]
    if keyword: clauses.append('k.keyword=?'); params.append(keyword)
    if city: clauses.append('s.city=?'); params.append(city)
    rows=c.execute('SELECT s.id AS store,k.keyword,COALESCE(p.status,\'not scheduled\') AS status,p.total,p.has_next,p.error,p.raw,s.name,s.city,k.volume FROM stores s CROSS JOIN keywords k LEFT JOIN pages p ON p.store=s.id AND p.keyword=k.keyword AND p.day=? AND p.page=1 WHERE '+' AND '.join(clauses),params).fetchall()
    if not rows:
        return {'error':'No search combinations found for the requested date and filters.'}
    results=c.execute('SELECT store,keyword,day,page,position,product_id,title,brand,price,mrp,in_stock,sponsored FROM results WHERE day=? ORDER BY position',(day,)).fetchall()
    page_rows={}
    for r in results: page_rows.setdefault((r['store'],r['keyword'],r['day'],r['page']),[]).append(tuple(r[field] for field in FIELDS))
    pages={}
    for page in c.execute('SELECT * FROM pages WHERE day=?', (day,)):
        pages[(page['store'],page['keyword'],page['day'],page['page'])]=dict(page)
    grouped={}
    for r in results:
        if r['page']==1: grouped.setdefault((r['store'],r['keyword']),[]).append(r)
    try:
        tracked_products = config_loader()
    except (OSError, ValueError, TypeError) as exc:
        return {'error': 'Invalid tracked-products configuration: ' + str(exc)}
    stats={}; details=[]; failures=[]; tracked=[]; full_complete=0; full_issues=[]
    for row in rows:
        entry=grouped.get((row['store'],row['keyword']),[])
        assessment=assess_search((row['store'],row['keyword'],day),pages,page_rows)
        error=None if assessment['first_valid'] else '; '.join(assessment['issues'])
        if assessment['complete']:
            full_complete+=1
        else:
            full_issues.append({'store_id':row['store'],'keyword':row['keyword'],'reasons':assessment['issues']})
        for product in tracked_products:
            if product.get('active', True) and row['keyword'] in product['keywords']:
                state=classify(product['product_id'], None if error else entry, row['status'] if row['status']!='ok' else 'invalid')
                tracked.append({'product_id':product['product_id'],'product':product['name'],'store_id':row['store'],'store':row['name'],'city':row['city'],'keyword':row['keyword'],'state':state,'reason':error})
        if error:
            failures.append({'store_id':row['store'],'keyword':row['keyword'],'reason':error})
            continue
        for mode in ('overall','organic','sponsored'):
            subset=entry if mode=='overall' else [r for r in entry if bool(r['sponsored'])==(mode=='sponsored')]
            a=stats.setdefault(mode,[0,0]); a[0]+=row['volume']*sum(r['brand'].casefold()=='peakfuel' for r in subset); a[1]+=row['volume']*len(subset)
        brand_rows=[r for r in entry if r['brand'].casefold()=='peakfuel']
        first=brand_rows[0] if brand_rows else None
        details.append({'store_id':row['store'],'store':row['name'],'city':row['city'],'keyword':row['keyword'],'monthly_searches':row['volume'],'total_results':row['total'],'first_screen':[{'position':r['position'],'brand':r['brand'],'title':r['title'],'product_id':r['product_id'],'sponsored':bool(r['sponsored']),'in_stock':bool(r['in_stock'])} for r in entry],'best_peakfuel_position':first['position'] if first else None,'best_peakfuel_sponsored':bool(first['sponsored']) if first else None,'organic_peakfuel':sum(r['brand'].casefold()=='peakfuel' and not r['sponsored'] for r in entry),'organic_slots':sum(not r['sponsored'] for r in entry),'sponsored_peakfuel':sum(r['brand'].casefold()=='peakfuel' and r['sponsored'] for r in entry),'sponsored_slots':sum(bool(r['sponsored']) for r in entry),'organic_brands':dict(Counter(r['brand'] for r in entry if not r['sponsored'])),'sponsored_brands':dict(Counter(r['brand'] for r in entry if r['sponsored'])),'peakfuel_out_of_stock':[r['title'] for r in entry if r['brand'].casefold()=='peakfuel' and not r['in_stock']]})
    def pct(mode):
        n,d=stats.get(mode,(0,0)); return round(100*n/d,1) if d else None
    later=c.execute('SELECT p.status,count(*) FROM pages p JOIN stores s ON s.id=p.store JOIN keywords k ON k.keyword=p.keyword WHERE p.day=? AND p.page>1' + (' AND p.keyword=?' if keyword else '') + (' AND s.city=?' if city else '') + ' GROUP BY p.status',[day]+([keyword] if keyword else [])+([city] if city else [])).fetchall()
    return {'day':day,'filters':{'keyword':keyword,'city':city},'coverage':{'measured':len(details),'expected':len(rows),'unmeasured':len(failures),'valid_empty':sum(d['total_results']==0 for d in details),'unmeasured_examples':failures[:12],'full_search_complete':full_complete,'full_search_incomplete':len(full_issues),'full_search_issue_examples':full_issues[:12]},'weighted_top8_share_percent':{mode:pct(mode) for mode in ('overall','organic','sponsored')},'weighted_slot_evidence':{mode:{'peakfuel':stats.get(mode,[0,0])[0],'all':stats.get(mode,[0,0])[1]} for mode in ('overall','organic','sponsored')},'ranking':{'top3_present':sum(d['best_peakfuel_position'] is not None and d['best_peakfuel_position']<=3 for d in details),'measured':len(details)},'tracked_products':tracked,'out_of_stock_observations':sum(len(d['peakfuel_out_of_stock']) for d in details) if details else None,'details':details,'later_page_status':dict(later),'method':'Weighted share = sum(monthly keyword searches × Peakfuel first-screen slots) / sum(monthly keyword searches × all first-screen slots), overall and by placement type. Empty and unmeasured searches contribute no slots. Keyword volume is a proxy, not store traffic. Stock is first-screen listings only.'}


def slot_evidence(rows, mode):
    numerator = sum(r['monthly_searches'] * (r['organic_peakfuel'] + r['sponsored_peakfuel'] if mode == 'overall' else r[f'{mode}_peakfuel']) for r in rows)
    denominator = sum(r['monthly_searches'] * (r['organic_slots'] + r['sponsored_slots'] if mode == 'overall' else r[f'{mode}_slots']) for r in rows)
    return {'peakfuel': numerator, 'all': denominator, 'share': 100 * numerator / denominator if denominator else None}


def share(rows, mode):
    return slot_evidence(rows, mode)['share']


def comparison(current, previous):
    key = lambda x: (x['store_id'], x['keyword'])
    current_rows = {key(r): r for r in current['details']}
    previous_rows = {key(r): r for r in previous.get('details', [])}
    keys = sorted(current_rows.keys() & previous_rows.keys())
    now = [current_rows[k] for k in keys]
    before = [{**previous_rows[k], 'monthly_searches': current_rows[k]['monthly_searches']} for k in keys]
    result = {'previous_day': previous.get('day'), 'matched': len(keys),
              'current_measured': len(current_rows), 'previous_measured': len(previous_rows),
              'matched_searches': [{'store_id': k[0], 'keyword': k[1]} for k in keys], 'evidence': {}}
    for mode in ('overall', 'organic', 'sponsored'):
        a, b = slot_evidence(now, mode), slot_evidence(before, mode)
        result[mode] = {'current': round(a['share'], 1) if a['share'] is not None else None,
                        'previous': round(b['share'], 1) if b['share'] is not None else None,
                        'change_pp': round(a['share'] - b['share'], 1) if a['share'] is not None and b['share'] is not None else None}
        result['evidence'][mode] = {'current': a, 'previous': b}
    return result


def trend(reports):
    if not reports or any('error' in r for r in reports):
        return {'matched': None, 'expected': None, 'points': [], 'error': 'One or more dates are unavailable.'}
    key = lambda r: (r['store_id'], r['keyword'])
    end_rows = {key(r): r for r in reports[-1]['details']}
    fixed = set(end_rows)
    for report_item in reports:
        fixed &= {key(r) for r in report_item['details']}
    points = []
    for report_item in reports:
        rows = [{**r, 'monthly_searches': end_rows[key(r)]['monthly_searches']} for r in report_item['details'] if key(r) in fixed]
        inputs = {mode: slot_evidence(rows, mode) for mode in ('overall', 'organic', 'sponsored')}
        points.append({'day': report_item['day'], **{mode: round(value['share'], 1) if value['share'] is not None else None for mode, value in inputs.items()}, 'evidence': inputs})
    return {'matched': len(fixed), 'expected': reports[-1]['coverage']['expected'], 'points': points,
            'matched_searches': [{'store_id': k[0], 'keyword': k[1]} for k in sorted(fixed)]}


def stock_groups(current):
    groups = {}
    for row in current['details']:
        for listing in row.get('first_screen', []):
            if listing['brand'].casefold() != 'peakfuel' or listing['in_stock']:
                continue
            key = (row['store_id'], listing['product_id'])
            item = groups.setdefault(key, {'store': row['store'], 'store_id': row['store_id'], 'city': row['city'], 'product': listing['title'], 'product_id': listing['product_id'], 'keywords': [], 'monthly_searches': 0})
            item['keywords'].append({'keyword': row['keyword'], 'position': listing['position']})
            item['monthly_searches'] = max(item['monthly_searches'], row['monthly_searches'])
    return sorted(groups.values(), key=lambda item: (-item['monthly_searches'], item['store_id'], item['product_id']))


def execute(report_fn, operation, start, end, keyword=None, city=None):
    """Execute a validated request. Every value and evidence item is deterministic."""
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if first > last or (last - first).days > 13:
        raise ValueError('Date range must be ordered and at most 14 days.')
    dates = [first.isoformat(), last.isoformat()] if operation == 'comparison' and first != last else [(first + timedelta(days=i)).isoformat() for i in range((last-first).days+1)]
    reports = [report_fn(day, keyword, city) for day in dates]
    scope = {'start': start, 'end': end, 'keyword': keyword, 'city': city}
    if any('error' in r for r in reports):
        return {'operation': operation, 'scope': scope, 'error': 'Requested dates or filters are unavailable.', 'missing_dates': [day for day, r in zip(dates, reports) if 'error' in r]}
    current = reports[-1]
    result = {'operation': operation, 'scope': scope, 'coverage': current['coverage'], 'method': current.get('method'), 'limitations': 'First-screen observations only; keyword volume is a proxy. Expected scope is derived from stored metadata and represented days, not a frozen run.'}
    if operation == 'status':
        result['values'] = current['weighted_top8_share_percent']; result['inputs'] = current['weighted_slot_evidence']; result['searches'] = current['details']
    elif operation == 'comparison':
        if len(reports) != 2:
            raise ValueError('Comparison requires two dates.')
        result['values'] = comparison(current, reports[0]); result['searches'] = {'previous': reports[0]['details'], 'current': current['details']}; result['coverage_previous'] = reports[0]['coverage']
    elif operation == 'trend':
        result['values'] = trend(reports); result['searches'] = [{'day': r['day'], 'details': r['details'], 'coverage': r['coverage']} for r in reports]
    elif operation == 'stock':
        result['values'] = stock_groups(current); result['searches'] = current['details']
    elif operation == 'coverage':
        result['values'] = [{'day': r['day'], **r['coverage']} for r in reports]
    elif operation == 'overview':
        result['values'] = {'status': current['weighted_top8_share_percent'], 'status_inputs': current['weighted_slot_evidence'], 'trend': trend(reports), 'stock': stock_groups(current)}
        if len(reports) > 1:
            result['values']['comparison'] = comparison(current, reports[0])
        result['searches'] = [{'day': r['day'], 'details': r['details'], 'coverage': r['coverage']} for r in reports]
    else:
        raise ValueError('Unsupported operation.')
    return result
