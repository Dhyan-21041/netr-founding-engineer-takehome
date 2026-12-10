"""Let the model select verified statements; the application renders their text."""
import json

from app.model_providers import ProviderError, model_json, PROVIDERS

RULES = """You help a brand manager understand search performance in 30 seconds.
- Trends and shares are more useful than exact counts.
- A number they can't trust is worse than no number. If something wasn't measured, say so. Never show it as zero.
- One clear message beats ten charts. They have 30 seconds.
Use only the calculated facts below. They describe first-screen search slots, not sales,
traffic or causes. Select facts that answer the question. Include coverage when partial
and disclose an unavailable metric if the question asks for it. Do not infer causes.
Return exactly a JSON object with one key "facts", containing an ordered list of
the supplied fact IDs. Do not provide prose, new numbers, or additional keys.
Calculated data and verified statements (JSON): """


def facts_for(evidence, scope):
    facts = {}
    if not evidence or evidence.get('error'):
        return facts
    metric = scope['metric']
    values = evidence['values']
    coverage = evidence['coverage']

    def share(label, value):
        facts[label] = ('First-screen share is unavailable.' if value is None
                        else f"Peakfuel held {value:.1f}% of the {metric} first-screen slots on {scope['end']}.")

    def comparison(value):
        change = value[metric]['change_pp']
        direction = 'unchanged' if change == 0 else 'up' if change is not None and change > 0 else 'down'
        facts['change'] = ('The change is unavailable because there is no comparable share for both days.'
                           if change is None else
                           f"For the {value['matched']} searches measured on both dates, share was {direction}"
                           + ('.' if change == 0 else f' {abs(change):.1f} percentage points.'))

    operation = evidence['operation']
    if operation == 'status':
        share('share', values[metric])
    elif operation == 'comparison':
        current, previous = values[metric]['current'], values[metric]['previous']
        facts['comparison'] = (f"Across the matched searches, {metric} share went from "
                               f"{'unavailable' if previous is None else f'{previous:.1f}%'} to "
                               f"{'unavailable' if current is None else f'{current:.1f}%'}. These values use the same searches on both days.")
        comparison(values)
    elif operation in ('trend', 'overview'):
        trend = values if operation == 'trend' else values['trend']
        if operation == 'overview':
            share('share', values['status'][metric])
            if 'comparison' in values:
                comparison(values['comparison'])
        points = trend['points']
        available = [point for point in points if point[metric] is not None]
        if len(points) > 1 and available:
            highest = max(point[metric] for point in available)
            peaks = [point['day'] for point in available if point[metric] == highest]
            qualifier = 'available comparable' if len(available) < len(points) else 'comparable'
            facts['peak'] = (f"The highest {qualifier} share was {highest:.1f}% on "
                             + ', '.join(peaks) + '.')
        if len(points) > 1 and points[0][metric] is not None and points[-1][metric] is not None:
            first, last = points[0][metric], points[-1][metric]
            facts['trend_summary'] = (f"Among the same {trend['matched']} searches measured every day, "
                                      f"{metric} share went from {first:.1f}% on {points[0]['day']} "
                                      f"to {last:.1f}% on {points[-1]['day']}.")
        for point in points:
            value = point[metric]
            facts['trend_' + point['day']] = (
                f"{point['day']}: {'unavailable' if value is None else f'{value:.1f}%'} "
                f"{metric} first-screen share.")
        facts['matched'] = f"Trend compares {trend['matched']} searches measured on every day."
        if operation == 'overview':
            facts['stock'] = ((f"{len(values['stock'])} product–store groups were observed out of stock on the final day."
                               if values['stock'] else 'No Peakfuel listings were observed out of stock on the measured first screens on the final day.') if coverage['measured']
                              else 'Stock observations are unavailable.')
    elif operation == 'stock':
        facts['stock'] = ((f"{len(values)} product–store groups were observed out of stock on measured first screens."
                           if values else 'No Peakfuel listings were observed out of stock on the measured first screens.')
                          if coverage['measured'] else 'Stock observations are unavailable.')
    elif operation == 'coverage':
        for item in values:
            facts['coverage_' + item['day']] = (
                f"{item['day']}: {item['measured']} of {item['expected']} first screens measured; "
                f"{item['full_search_complete']} of {item['expected']} full searches complete.")
    facts['coverage'] = (f"Final-day coverage: {coverage['measured']} of {coverage['expected']} "
                         "first screens measured; "
                         f"{coverage['full_search_complete']} of {coverage['expected']} full searches complete.")
    facts['limitation'] = ('First-screen slot share is weighted by keyword search volume, a proxy rather '
                           'than measured traffic. Stock is based on first-screen observations.')
    return facts


def summarize(question, provider, result):
    if not result.get('evidence') or result['evidence'].get('error'):
        return result
    facts = facts_for(result['evidence'], result['scope'])
    operation = result['evidence']['operation']
    required = {
        'status': ['share'], 'comparison': ['comparison', 'change'],
        'trend': ['trend_summary'] if 'trend_summary' in facts else [key for key in facts if key.startswith('trend_')],
        'overview': ['share'], 'stock': ['stock'],
        'coverage': [key for key in facts if key.startswith('coverage_')],
    }[operation]
    defaults = [key for key in ('change', 'trend_summary', 'peak', 'stock')
                if key in facts and key not in required] if operation in ('overview', 'trend') else []
    coverage = result['evidence']['coverage']

    def render(ids, source):
        ordered = required + [key for key in ids if key not in required]
        if coverage['measured'] < coverage['expected'] and 'coverage' not in ordered:
            ordered.append('coverage')
        return {**result, 'answer': '\n'.join(facts[key] for key in ordered), 'answer_source': source}

    if provider not in PROVIDERS:
        return render(defaults, 'verified deterministic answer')
    instruction = RULES + json.dumps({'scope': result['scope'], 'facts': facts}, ensure_ascii=False)
    try:
        selection = model_json(provider, instruction, {'question': question})
        ids = selection.get('facts') if isinstance(selection, dict) and set(selection) == {'facts'} else None
        if (not isinstance(ids, list) or not ids or len(ids) > len(facts)
                or any(not isinstance(key, str) or key not in facts for key in ids)
                or len(ids) != len(set(ids))):
            raise ValueError('Invalid fact selection')
        return render(ids, 'verified fact selection')
    except (ProviderError, ValueError, TypeError, KeyError, TimeoutError):
        return render(defaults, 'verified deterministic answer')
