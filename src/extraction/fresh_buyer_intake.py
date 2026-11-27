"""Screen bounded public buyer-discovery snapshots without promoting them to evidence."""
import argparse
import json
import re
import ssl
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

try:
    import certifi
except ImportError:  # The system trust store is also supported.
    certifi = None


_FREELANCER_API = 'https://www.freelancer.com/api/projects/0.1/projects/'
_MAX_PROJECT_LOOKUPS = 20
_MAX_RESPONSE_BYTES = 256 * 1024
_STOP_HTTP_CODES = {401, 403, 429}


def _fetch_freelancer_project(project_id):
    url = f'{_FREELANCER_API}{project_id}/'
    request = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'research-auto/0.1.0'})
    context = ssl.create_default_context(cafile=certifi.where() if certifi else None)
    with urlopen(request, timeout=8, context=context) as response:
        if response.geturl() != url:
            return {'error': 'UNEXPECTED_REDIRECT'}
        body = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(body) > _MAX_RESPONSE_BYTES:
        return {'error': 'RESPONSE_TOO_LARGE'}
    return json.loads(body)


def _lookup_freelancer_projects(rows):
    project_ids = [
        row['project_id'] for row in rows
        if row['key'].startswith('freelancer:') and row['access'] == 'DIRECT_OPEN'
        and row['disposition'] not in ('DUPLICATE_ID', 'REJECTED_SCOPE')
    ]
    if len(project_ids) > _MAX_PROJECT_LOOKUPS:
        raise ValueError(f'Freelancer lookup accepts up to {_MAX_PROJECT_LOOKUPS} distinct projects per run')
    receipts = {}
    stop_code = None
    for project_id in project_ids:
        if stop_code is not None:
            receipts[project_id] = {'error': f'NOT_REQUESTED_AFTER_HTTP_{stop_code}'}
            continue
        try:
            receipts[project_id] = _fetch_freelancer_project(project_id)
        except HTTPError as error:
            receipts[project_id] = {'error': f'HTTP_{error.code}'}
            if error.code in _STOP_HTTP_CODES:
                stop_code = error.code
        except OSError:
            receipts[project_id] = {'error': 'TRANSPORT_ERROR'}
        except (UnicodeDecodeError, ValueError):
            receipts[project_id] = {'error': 'INVALID_RESPONSE'}
    return receipts


def _freelancer_date(record, receipt):
    project_id = record['project_id']
    source_url = f'{_FREELANCER_API}{project_id}/'
    if not isinstance(receipt, dict) or receipt.get('source_url', source_url) != source_url:
        return {'source_url': source_url, 'error': 'INVALID_RECEIPT'}, None
    fields = receipt.get('result')
    if receipt.get('status') != 'success' or not isinstance(fields, dict):
        error = receipt.get('error')
        if not isinstance(error, str) or not re.fullmatch(r'[A-Z0-9_]{1,40}', error):
            error = 'INVALID_RESPONSE'
        return {'source_url': source_url, 'error': error}, None
    seo_url = fields.get('seo_url')
    record_path = unquote(urlsplit(record['url']).path).removeprefix('/projects/').rstrip('/').casefold()
    if (type(fields.get('id')) is not int or str(fields['id']) != project_id
            or not isinstance(seo_url, str) or seo_url.rstrip('/').casefold() != record_path):
        return {'source_url': source_url, 'error': 'PROJECT_MISMATCH'}, None
    submitted = fields.get('time_submitted')
    if type(submitted) is not int or submitted <= 0:
        return {'source_url': source_url, 'error': 'INVALID_SUBMISSION_TIME'}, None
    try:
        day = datetime.fromtimestamp(submitted, timezone.utc).date()
    except (OverflowError, OSError, ValueError):
        return {'source_url': source_url, 'error': 'INVALID_SUBMISSION_TIME'}, None
    normalized = {'id': fields['id'], 'seo_url': seo_url, 'time_submitted': submitted}
    for key in ('status', 'sub_status'):
        value = fields.get(key)
        if isinstance(value, str) and re.fullmatch(r'[a-z0-9_]{1,40}', value):
            normalized[key] = value
    return {'source_url': source_url, 'status': 'success', 'result': normalized}, day


def job_key(record):
    url = urlsplit(record['url'])
    if url.scheme != 'https' or url.username or url.password:
        raise ValueError('Expected a public HTTPS source URL')
    if url.hostname == 'www.upwork.com':
        match = re.search(r'/freelance-jobs/apply/[^/]+_~(\d+)/?$', url.path)
        if not match:
            raise ValueError('Not an individual Upwork buyer listing')
        return 'upwork:' + match.group(1)
    if url.hostname == 'www.freelancer.com' and url.path.startswith('/projects/'):
        project_id = record.get('project_id')
        if not isinstance(project_id, str) or not re.fullmatch(r'[1-9][0-9]*', project_id):
            raise ValueError('Freelancer project ID must be observed')
        return 'freelancer:' + project_id
    raise ValueError('Unsupported source')


def screen(spec, *, freelancer_receipts=None):
    as_of = date.fromisoformat(spec['as_of'])
    cutoff = as_of - timedelta(days=89)
    if freelancer_receipts is not None and not isinstance(freelancer_receipts, dict):
        raise ValueError('Freelancer receipts must be keyed by project ID')
    receipts = freelancer_receipts or {}
    used_receipts = {}
    arms = spec['arms']
    if not isinstance(arms,dict) or not arms or any(not isinstance(q,int) or isinstance(q,bool) or not 1<=q<=20 for q in arms.values()):
        raise ValueError('Invalid frozen per-arm caps')
    counts = Counter(); seen = set(); group = defaultdict(list); rows = []
    for r in spec['records']:
        arm = r['arm']; counts[arm] += 1
        if arm not in arms or counts[arm]>arms[arm]:
            raise ValueError('Exceeded frozen arm cap')
        key = job_key(r)
        if r['fit'] not in ('direct','adjacent','reject') or r['access'] not in ('INDEX_ONLY','DIRECT_OPEN','DIRECT_BLOCKED') or r['date_precision'] not in ('DAY','RELATIVE','UNKNOWN'):
            raise ValueError('Invalid observation classification')
        day = r.get('published_date')
        if r['date_precision']=='DAY':
            published = date.fromisoformat(day)
            freshness = 'RECENT_DAY_ONLY' if cutoff<=published<=as_of else 'OUTSIDE_WINDOW'
        else:
            if day is not None:
                raise ValueError('Do not invent an exact date from relative text')
            age_band = r.get('reported_age_band','UNKNOWN')
            if age_band not in ('UNKNOWN','CLEARLY_OLDER_THAN_90D') or (age_band=='CLEARLY_OLDER_THAN_90D' and r['date_precision']!='RELATIVE'):
                raise ValueError('Invalid relative-age annotation')
            freshness = 'OUTSIDE_WINDOW' if age_band=='CLEARLY_OLDER_THAN_90D' else 'UNKNOWN'
        prior = key in seen; seen.add(key)
        date_fields = {}
        api_award = False
        if key.startswith('freelancer:') and not prior and r['access']=='DIRECT_OPEN' and r['fit']!='reject':
            project_id = r['project_id']
            if project_id in receipts:
                receipt, api_day = _freelancer_date(r, receipts[project_id])
                used_receipts[project_id] = receipt
                if api_day is not None:
                    freshness = 'RECENT_API_DATE' if cutoff <= api_day <= as_of else 'OUTSIDE_WINDOW'
                    date_fields = {
                        'published_date': api_day.isoformat(),
                        'date_precision': 'DAY',
                        'publication_date_source': 'FREELANCER_API',
                        'original_date_observation': {
                            'published_date': day,
                            'date_precision': r['date_precision'],
                            'reported_age_band': r.get('reported_age_band'),
                        },
                    }
                    project = receipt['result']
                    api_award = project.get('status') == 'closed' and project.get('sub_status') == 'closed_awarded'
        budget = r.get('budget')
        if budget is not None:
            lo,hi = budget['low'],budget['high']
            if not all(type(v) in (int,float) and 0<v<1e9 for v in (lo,hi)) or lo>hi or budget['currency'] not in ('USD','EUR','INR','KRW','CAD','AUD') or budget['unit'] not in ('fixed','hourly'):
                raise ValueError('Invalid stated budget')
        recurrence = r.get('recurrence','UNKNOWN')
        contract = r.get('contract_signal','UNKNOWN')
        family = r.get('possible_duplicate_family',key)
        if recurrence not in ('RECURRING_TASK','ONE_OFF','UNKNOWN') or contract not in ('AWARDED_DISPLAYED','HIRING_DISPLAYED','IN_PROGRESS_DISPLAYED','CLOSED','UNKNOWN') or not isinstance(family,str) or not family.strip():
            raise ValueError('Invalid recurrence, contract or overlap annotation')
        award_evidence = 'UNKNOWN'
        if api_award:
            award_evidence = 'FREELANCER_API'
        elif contract == 'AWARDED_DISPLAYED':
            award_evidence = 'LISTING_DISPLAY'
        reason = 'DUPLICATE_ID' if prior else 'REJECTED_SCOPE' if r['fit']=='reject' else 'STALE_OR_FUTURE' if freshness=='OUTSIDE_WINDOW' else 'REVIEW_REQUIRED'
        row = {**r, **date_fields, 'key': key, 'freshness': freshness, 'disposition': reason,
               'recurrence': recurrence, 'contract_signal': contract, 'possible_duplicate_family': family,
               'award_evidence': award_evidence, 'actual_payment': 'UNKNOWN', 'independence': 'UNKNOWN',
               'official_recent_case': False}
        if date_fields:
            row.pop('reported_age_band', None)
        rows.append(row)
        if reason=='REVIEW_REQUIRED': group[arm].append(row)
    summary = {}
    for arm in arms:
        eligible=group[arm]; direct=[r for r in eligible if r['fit']=='direct']
        summary[arm] = {
            'screened': counts[arm],
            'review_candidates': len(eligible),
            'direct': len(direct),
            'direct_description_families': len({r['possible_duplicate_family'] for r in direct}),
            'direct_recurring_task_families': len({
                r['possible_duplicate_family'] for r in direct if r['recurrence'] == 'RECURRING_TASK'
            }),
            'direct_contract_signal_families': len({
                r['possible_duplicate_family'] for r in direct
                if r['award_evidence'] != 'UNKNOWN' or r['contract_signal'] in ('HIRING_DISPLAYED', 'IN_PROGRESS_DISPLAYED')
            }),
            'direct_award_signal_families': len({
                r['possible_duplicate_family'] for r in direct if r['award_evidence'] != 'UNKNOWN'
            }),
            'direct_hiring_signal_families': len({
                r['possible_duplicate_family'] for r in direct if r['contract_signal'] == 'HIRING_DISPLAYED'
            }),
            'recent_day_only_direct': sum(r['freshness'] == 'RECENT_DAY_ONLY' for r in direct),
            'recent_api_date_direct': sum(r['freshness'] == 'RECENT_API_DATE' for r in direct),
            'direct_with_budget': sum(r.get('budget') is not None for r in direct),
            'direct_with_confirmed_independence': 0, 'official_recent_cases': 0,
            'verified_payments': 0, 'decision': 'HOLD',
        }
    result = {'as_of': spec['as_of'], 'cutoff_day': cutoff.isoformat(), 'source_mode': 'SEARCH_SNAPSHOT_REVIEW_ONLY',
              'summary': summary, 'records': rows, 'verified_opportunities': 0, 'official_top20': None}
    if freelancer_receipts is not None:
        result['freelancer_receipts'] = used_receipts
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('output', type=Path)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--fetch-freelancer', action='store_true', help='look up dates for open public project pages')
    source.add_argument('--freelancer-receipts', type=Path, help='reuse receipts from a saved result without network access')
    args = parser.parse_args(argv)
    spec = json.loads(args.snapshot.read_text(encoding='utf-8'))
    result = screen(spec)
    if args.fetch_freelancer:
        if args.output.exists():
            raise FileExistsError(args.output)
        result = screen(spec, freelancer_receipts=_lookup_freelancer_projects(result['records']))
    elif args.freelancer_receipts:
        saved = json.loads(args.freelancer_receipts.read_text(encoding='utf-8'))
        result = screen(spec, freelancer_receipts=saved['freelancer_receipts'])
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result['summary'], ensure_ascii=False, indent=2))


if __name__=='__main__': main()
