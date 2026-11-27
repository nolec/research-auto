import copy
import json
from datetime import datetime, timezone
from urllib.error import HTTPError

import pytest

from src.extraction import fresh_buyer_intake
from src.extraction.fresh_buyer_intake import screen


def snapshot():
    row={'arm':'quality','url':'https://www.upwork.com/freelance-jobs/apply/Example_~123/','date_precision':'DAY','published_date':'2026-11-10','access':'DIRECT_BLOCKED','fit':'direct','budget':{'low':10,'high':20,'currency':'USD','unit':'fixed'}}
    return {'as_of':'2026-11-22','arms':{'quality':5},'records':[row]}


def test_recent_budget_is_not_payment_or_independence():
    result=screen(snapshot()); s=result['summary']['quality']; r=result['records'][0]
    assert s['recent_day_only_direct']==1 and s['direct_with_budget']==1
    assert s['verified_payments']==s['direct_with_confirmed_independence']==s['official_recent_cases']==0
    assert r['actual_payment']=='UNKNOWN' and s['decision']=='HOLD'


def test_dedup_ignores_slug_and_tracks_cap():
    s=snapshot(); r=copy.deepcopy(s['records'][0]); r['url']='https://www.upwork.com/freelance-jobs/apply/Changed-Title_~123/?tracking=x'; s['records'].append(r)
    assert screen(s)['records'][1]['disposition']=='DUPLICATE_ID'
    s['arms']['quality']=1
    with pytest.raises(ValueError,match='cap'): screen(s)


def test_relative_date_and_stale_are_not_recent():
    s=snapshot(); s['records'][0].update(published_date='2026-08-01'); assert screen(s)['records'][0]['disposition']=='STALE_OR_FUTURE'
    s['records'][0].update(date_precision='RELATIVE',published_date=None); assert screen(s)['records'][0]['freshness']=='UNKNOWN'
    s['records'][0]['published_date']='2026-11-20'
    with pytest.raises(ValueError,match='exact date'): screen(s)


def test_reject_seller_catalog_or_missing_project_id():
    s=snapshot(); s['records'][0]['url']='https://www.upwork.com/services/product/test'
    with pytest.raises(ValueError): screen(s)


def test_duplicate_description_family_and_recurrence_do_not_establish_independence():
    s=snapshot(); r=s['records'][0]; r.update(possible_duplicate_family='same',recurrence='RECURRING_TASK',contract_signal='AWARDED_DISPLAYED')
    duplicate=copy.deepcopy(r); duplicate['url']='https://www.upwork.com/freelance-jobs/apply/Other_~456/'; s['records'].append(duplicate)
    summary=screen(s)['summary']['quality']
    assert summary['direct']==2 and summary['direct_description_families']==1
    assert summary['direct_recurring_task_families']==summary['direct_contract_signal_families']==1
    assert summary['verified_payments']==summary['direct_with_confirmed_independence']==0


def test_explicit_historical_relative_age_excludes_without_inventing_date():
    s=snapshot(); s['records'][0].update(date_precision='RELATIVE',published_date=None,reported_age_band='CLEARLY_OLDER_THAN_90D')
    row=screen(s)['records'][0]
    assert row['disposition']=='STALE_OR_FUTURE' and row['published_date'] is None
    s['records'][0]['url']='https://www.freelancer.com/projects/test'
    with pytest.raises(ValueError): screen(s)


def freelancer_snapshot():
    spec = snapshot()
    spec['records'][0].update(
        url='https://www.freelancer.com/projects/epub/Book-Formatting/',
        project_id='123', access='DIRECT_OPEN', date_precision='RELATIVE',
        published_date=None, contract_signal='HIRING_DISPLAYED',
    )
    return spec


def freelancer_payload(day, sub_status='closed_awarded'):
    submitted = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    return {'status': 'success', 'result': {
        'id': 123, 'seo_url': 'epub/book-formatting', 'time_submitted': int(submitted.timestamp()),
        'status': 'closed', 'sub_status': sub_status, 'payment_status': 'paid',
    }}


@pytest.mark.parametrize(('day', 'expected', 'disposition'), [
    ('2026-08-25', 'RECENT_API_DATE', 'REVIEW_REQUIRED'),
    ('2026-08-24', 'OUTSIDE_WINDOW', 'STALE_OR_FUTURE'),
    ('2026-11-23', 'OUTSIDE_WINDOW', 'STALE_OR_FUTURE'),
])
def test_official_project_date_controls_ninety_day_window(day, expected, disposition):
    spec = freelancer_snapshot()
    spec['records'][0]['reported_age_band'] = 'CLEARLY_OLDER_THAN_90D'
    result = screen(spec, freelancer_receipts={'123': freelancer_payload(day)})
    row = result['records'][0]
    assert result['cutoff_day'] == '2026-08-25'
    assert row['published_date'] == day and row['freshness'] == expected
    assert row['disposition'] == disposition
    assert row['original_date_observation']['published_date'] is None
    assert row['publication_date_source'] == 'FREELANCER_API'
    assert row['actual_payment'] == 'UNKNOWN' and row['official_recent_case'] is False
    assert row['award_evidence'] == 'FREELANCER_API'
    assert row['contract_signal'] == 'HIRING_DISPLAYED'
    assert 'payment_status' not in result['freelancer_receipts']['123']['result']
    summary = result['summary']['quality']
    assert summary['recent_api_date_direct'] == (expected == 'RECENT_API_DATE')
    assert summary['verified_payments'] == 0


@pytest.mark.parametrize(('field', 'wrong'), [
    ('id', 456), ('seo_url', 'epub/other-project'), ('time_submitted', True),
])
def test_bad_metadata_retains_original_observation(field, wrong):
    payload = freelancer_payload('2026-11-03')
    payload['result'][field] = wrong
    result = screen(freelancer_snapshot(), freelancer_receipts={'123': payload})
    assert result['records'][0]['freshness'] == 'UNKNOWN'
    assert result['records'][0]['published_date'] is None
    assert result['records'][0]['award_evidence'] == 'UNKNOWN'
    assert result['freelancer_receipts']['123']['error']


def test_cli_fetches_open_projects_once_and_supports_offline_replay(tmp_path, monkeypatch):
    spec = freelancer_snapshot()
    spec['records'].append(copy.deepcopy(spec['records'][0]))
    spec['records'].append({
        **spec['records'][0], 'project_id': '789',
        'access': 'DIRECT_BLOCKED', 'contract_signal': 'UNKNOWN',
    })
    path = tmp_path / 'snapshot.json'
    path.write_text(json.dumps(spec))
    first = tmp_path / 'first.json'
    second = tmp_path / 'second.json'
    calls = []

    def fetch(project_id):
        calls.append(project_id)
        return freelancer_payload('2026-10-26', 'frozen_timeout')

    monkeypatch.setattr(fresh_buyer_intake, '_fetch_freelancer_project', fetch)
    fresh_buyer_intake.main([str(path), str(first), '--fetch-freelancer'])
    fresh_buyer_intake.main([str(path), str(second), '--freelancer-receipts', str(first)])
    assert calls == ['123']
    assert json.loads(first.read_text()) == json.loads(second.read_text())
    result = json.loads(first.read_text())
    assert result['records'][0]['award_evidence'] == 'UNKNOWN'
    assert result['records'][1]['disposition'] == 'DUPLICATE_ID'
    assert result['records'][2]['freshness'] == 'UNKNOWN'
    assert result['summary']['quality']['direct_hiring_signal_families'] == 1
    assert result['summary']['quality']['direct_award_signal_families'] == 0


def test_api_access_restriction_stops_future_lookups_without_discarding_rows(tmp_path, monkeypatch):
    spec = freelancer_snapshot()
    spec['records'].append({**spec['records'][0], 'project_id': '456'})
    path = tmp_path / 'snapshot.json'
    path.write_text(json.dumps(spec))
    out = tmp_path / 'result.json'
    calls = []

    def blocked(project_id):
        calls.append(project_id)
        raise HTTPError('https://www.freelancer.com/', 403, 'Forbidden', {}, None)

    monkeypatch.setattr(fresh_buyer_intake, '_fetch_freelancer_project', blocked)
    fresh_buyer_intake.main([str(path), str(out), '--fetch-freelancer'])
    result = json.loads(out.read_text())
    assert calls == ['123']
    assert [row['freshness'] for row in result['records']] == ['UNKNOWN', 'UNKNOWN']
    assert result['freelancer_receipts']['123']['error'] == 'HTTP_403'
    assert result['freelancer_receipts']['456']['error'] == 'NOT_REQUESTED_AFTER_HTTP_403'
