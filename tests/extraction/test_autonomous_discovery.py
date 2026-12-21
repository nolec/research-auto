from datetime import datetime, timezone
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def question(qid, day, body):
    return {
        'question_id': qid, 'owner': {'user_id': qid},
        'creation_date': int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()),
        'content_license': 'CC BY-SA 4.0',
        'link': f'https://graphicdesign.stackexchange.com/questions/{qid}/labels',
        'title': 'Printable label alignment', 'body': body,
    }


def test_no_topic_cli_collects_linked_followup_before_v2(tmp_path, monkeypatch):
    from src.extraction import autonomous_discovery as discovery

    calls = []
    first = question(1, '2026-12-06', 'I need consistent alignment for printable labels in a template.')
    new = question(2, '2026-09-08', 'Several printable labels drift when printed from my template.')
    stale = question(3, '2026-09-07', 'My printer placed the labels outside the template edges.')

    class StackExchange:
        def fetch_questions(self, **kwargs):
            calls.append(kwargs)
            items = []
            if kwargs['site'] == 'graphicdesign':
                items = [first, new, stale] if kwargs.get('search') == 'label alignment' else [first]
            return SimpleNamespace(page=SimpleNamespace(items=items, quota_remaining=200, backoff=None))

    class Ted:
        def fetch_notices(self, **kwargs):
            return SimpleNamespace(page=SimpleNamespace(notices=[]))

    def plan(stage, items, prompt, schema):
        assert stage == 'followup-plan'
        assert items[0]['id'] == 'stackexchange:graphicdesign:1'
        return {'document_id': stage, 'candidate': {
            'task': 'Align printable labels', 'site': 'graphicdesign', 'queries': ['InDesign printable labels'],
            'operation_query': 'label alignment',
            'source_ids': [items[0]['id']],
        }}

    def assess(packet, root):
        assert packet['as_of'] == '2026-12-06'
        assert [r['id'] for r in packet['records']] == ['stackexchange:graphicdesign:1', 'stackexchange:graphicdesign:2']
        root.mkdir()
        (root / 'assessment.json').write_text(json.dumps({'candidates': [
            {'id': 'group-001', 'references': [{'role': 'user', 'source_id': r['id']} for r in packet['records']]},
        ]}))
        return {'status': 'REVIEW_COMPLETE', 'decision_counts': {'HOLD': 1}}

    monkeypatch.setattr(discovery.fresh, 'HttpStackExchangeTransport', StackExchange)
    monkeypatch.setattr(discovery.fresh, 'HttpTedTransport', Ted)
    monkeypatch.setattr(discovery.fresh.pilot, 'RUN_ROOT', tmp_path)
    monkeypatch.setattr(discovery.cross.v2, '_call', plan)
    monkeypatch.setattr(discovery.cross, 'run', assess)
    root = tmp_path / 'run'
    assert discovery.main(['--as-of', '2026-12-06', '--out-dir', str(root)]) == 0
    followups = [row for row in calls if row.get('search')]
    assert [row['search'] for row in followups] == ['InDesign printable labels', 'label alignment']
    assert all(row['published_after'] == '2026-09-08T00:00:00Z' for row in calls)
    result = json.loads((root / 'result.json').read_text())
    assert result['market'] == 'overseas'
    assert result['matched_followup'] == {'group-001': ['stackexchange:graphicdesign:2']}
    assert result['decision_counts'] == {'HOLD': 1}
    selected = json.loads((root / 'plan.json').read_text())['candidate']
    assert selected['support'][0]['excerpt'] == 'I need consistent alignment for printable labels in a template.'
    followup = json.loads((root / 'followup.json').read_text())
    operation = next(row for row in followup['requests']
                     if row['source'] == 'stackexchange' and row['query'] == 'label alignment')
    assert operation['accepted_source_ids'] == ['stackexchange:graphicdesign:2']


def test_domestic_cli_passes_only_recent_domestic_sources_to_v2(tmp_path, monkeypatch):
    from src.extraction import autonomous_discovery as discovery

    packet = tmp_path / 'reviewed.json'
    packet.write_text(json.dumps({'as_of': '2026-12-06', 'records': [
        {'id': 'wishket:1', 'role': 'buyer', 'url': 'https://www.wishket.com/project/1/',
         'published_date': '2026-09-09', 'summary': '엑셀 파일을 한 표로 통합합니다.'},
        {'id': 'sellermoim:2', 'role': 'user', 'url': 'https://sellermoim.com/post/2',
         'published_date': '2026-12-06', 'summary': '매주 주문 엑셀을 합치는 데 시간이 걸립니다.'},
        {'id': 'wishket:3', 'role': 'buyer', 'url': 'https://www.wishket.com/project/3/',
         'published_date': '2026-09-08', 'summary': '지난 엑셀 자동화 발주입니다.'},
    ]}), encoding='utf-8')

    def unexpected():
        pytest.fail('The domestic run must not initialize an overseas collector')

    def assess(spec, root):
        assert root.name == 'v2'
        assert spec['as_of'] == '2026-12-07'
        assert [row['id'] for row in spec['records']] == ['wishket:1', 'sellermoim:2']
        return {'status': 'REVIEW_COMPLETE', 'decision_counts': {'HOLD': 1}}

    monkeypatch.setattr(discovery.fresh, 'HttpStackExchangeTransport', unexpected)
    monkeypatch.setattr(discovery.fresh, 'HttpTedTransport', unexpected)
    monkeypatch.setattr(discovery.cross, 'run', assess)
    root = tmp_path / 'domestic'
    assert discovery.main(['--market', 'domestic', '--domestic-input', str(packet),
                           '--as-of', '2026-12-07', '--out-dir', str(root)]) == 0
    result = json.loads((root / 'result.json').read_text())
    assert result['market'] == 'domestic'
    assert result['seed_sources'] == 2
    assert json.loads((root / 'seed.json').read_text())['out_of_window'] == ['wishket:3']


def test_domestic_cli_rejects_a_known_overseas_source_before_v2(tmp_path, capsys):
    from src.extraction import autonomous_discovery as discovery

    packet = tmp_path / 'mixed.json'
    packet.write_text(json.dumps({'as_of': '2026-12-07', 'records': [
        {'id': 'stackexchange:graphicdesign:1', 'role': 'user',
         'url': 'https://graphicdesign.stackexchange.com/questions/1', 'market': 'domestic',
         'published_date': '2026-12-06', 'summary': 'Merge overlapping shapes.'},
    ]}))
    root = tmp_path / 'domestic'
    with pytest.raises(SystemExit) as error:
        discovery.main(['--market', 'domestic', '--domestic-input', str(packet),
                        '--as-of', '2026-12-07', '--out-dir', str(root)])
    assert error.value.code == 2
    assert 'overseas source' in capsys.readouterr().err
    assert not root.exists()


def test_overseas_history_ignores_domestic_run(tmp_path):
    from src.extraction import autonomous_discovery as discovery

    root = tmp_path / 'domestic'
    root.mkdir()
    (root / 'result.json').write_text(json.dumps({'market': 'domestic', 'candidate': 'Label alignment'}))
    (root / 'seed.json').write_text(json.dumps({'records': [{
        'id': 'wishket:1', 'url': 'https://wishket.com/project/1/', 'excerpt': '라벨의 정렬을 맞춰 주세요.',
    }]}))
    state, tasks = discovery._history([tmp_path])
    assert not state.old_ids
    assert not tasks


@pytest.mark.parametrize(('source_id', 'queries', 'operation_query', 'reason'), [
    ('fabricated', ['printable labels'], 'label alignment', 'collected seed sources'),
    ('seed', ['printable labels', 'Printable Labels'], 'label alignment', 'distinct'),
    ('seed', ['labels OR "anything"'], 'label alignment', 'plain task keywords'),
    ('seed', ['printable labels'], 'Printable Labels', 'distinct'),
    ('seed', ['printable labels'], 'align printable labels', 'one or two words'),
    ('seed', ['printable labels'], '1000 labels', 'without numbers'),
])
def test_rejects_ungrounded_or_invalid_followup_plan(source_id, queries, operation_query, reason):
    from src.extraction import autonomous_discovery as discovery

    rows = [{'id': 'seed', 'role': 'user', 'arm': 'graphicdesign', 'summary': 'I need to align printable labels.',
             'excerpt': 'I need to align printable labels.'}]

    def call(stage, *_):
        return {'document_id': stage, 'candidate': {
            'task': 'Align printable labels', 'site': 'graphicdesign', 'queries': queries,
            'operation_query': operation_query,
            'source_ids': [source_id],
        }}

    with pytest.raises(ValueError, match=reason):
        discovery._plan(rows, call)


def test_empty_search_tries_another_observed_candidate_before_v2(tmp_path, monkeypatch):
    from src.extraction import autonomous_discovery as discovery

    seed = {'records': [{'id': 'first'}, {'id': 'second'}], 'requests': []}
    extra = {'records': [{'id': 'new'}], 'requests': []}
    selections = []

    def plan(records, call):
        selections.append([row['id'] for row in records])
        source_id = records[0]['id']
        return {'task': source_id, 'source_ids': [source_id]}

    def collect(window, state, se, ted, *, candidate=None):
        if candidate is None:
            return seed
        return extra if candidate['task'] == 'second' else {'records': [], 'requests': []}

    def assess(packet, output):
        assert [row['id'] for row in packet['records']] == ['second', 'new']
        return {'status': 'INCOMPLETE', 'stage': 'model fixture'}

    monkeypatch.setattr(discovery, '_plan', plan)
    monkeypatch.setattr(discovery, '_collect', collect)
    monkeypatch.setattr(discovery.cross, 'run', assess)
    root = tmp_path / 'run'
    result = discovery.run(discovery.date(2026, 12, 6), root, se=None, ted=None)
    assert selections == [['first', 'second'], ['second']]
    assert result['candidate'] == 'second'


def test_history_skips_seen_sources_and_equivalent_task_before_followup(tmp_path, monkeypatch):
    from src.extraction import autonomous_discovery as discovery

    old = tmp_path / 'previous'
    old.mkdir()
    seen = {'id': 'stackexchange:graphicdesign:1', 'url': 'https://graphicdesign.stackexchange.com/questions/1',
            'excerpt': 'A previous author needed documents translated to another language.'}
    (old / 'seed.json').write_text(json.dumps({'records': [seen]}))
    (old / 'result.json').write_text(json.dumps({'candidate': 'Translate supplied documents'}))
    translation = question(2, '2026-12-07', 'Can someone convert our product leaflet to another language?')
    labels = question(3, '2026-12-07', 'Can someone correct the alignment of our printable label template?')
    new = question(4, '2026-12-06', 'My print labels are misaligned when I export the template.')
    search_calls = []

    class StackExchange:
        def fetch_questions(self, **kwargs):
            items = []
            if kwargs['site'] == 'graphicdesign':
                query = kwargs.get('search')
                if query:
                    search_calls.append(query)
                items = [question(1, '2026-12-07', seen['excerpt']), new] if query else [
                    question(1, '2026-12-07', seen['excerpt']), translation, labels,
                ]
            return SimpleNamespace(page=SimpleNamespace(items=items, quota_remaining=200, backoff=None))

    class Ted:
        def fetch_notices(self, **kwargs):
            return SimpleNamespace(page=SimpleNamespace(notices=[]))

    def model(stage, items, prompt, schema):
        if stage == 'candidate-history':
            assert 'Translate supplied documents' in items['previous']
            matched = 'Translate supplied documents' if items['candidate'].startswith('Convert') else None
            return {'document_id': stage, 'matched_task': matched}
        seeds = items['sources']
        assert all(row['id'] != seen['id'] for row in seeds)
        source_id = seeds[0]['id']
        repeated = source_id.endswith(':2')
        return {'document_id': stage, 'candidate': {
            'task': 'Convert leaflets into another language' if repeated else 'Align printable labels',
            'site': 'graphicdesign', 'queries': ['leaflet localization' if repeated else 'printable labels'],
            'operation_query': 'document translation' if repeated else 'label alignment',
            'source_ids': [source_id],
        }}

    def assess(packet, output):
        assert [row['id'] for row in packet['records']] == [
            'stackexchange:graphicdesign:3', 'stackexchange:graphicdesign:4',
        ]
        return {'status': 'INCOMPLETE', 'stage': 'model fixture'}

    monkeypatch.setattr(discovery.cross, 'run', assess)
    root = tmp_path / 'new'
    result = discovery.run(discovery.date(2026, 12, 7), root, se=StackExchange(), ted=Ted(), call=model,
                           history_dirs=[tmp_path])
    assert search_calls == ['printable labels', 'label alignment']
    assert result['candidate'] == 'Align printable labels'
    attempt = json.loads((root / 'followup-attempt-1.json').read_text())
    assert attempt['duplicate_of'] == 'Translate supplied documents'


def test_invalid_plan_gets_one_bounded_retry(tmp_path, monkeypatch):
    from src.extraction import autonomous_discovery as discovery

    records = [{'id': 'seed'}]
    plan = Mock(side_effect=[ValueError('invalid query'), None])
    search = Mock()
    monkeypatch.setattr(discovery, '_plan', plan)
    monkeypatch.setattr(discovery, '_collect', search)
    assert discovery._follow_seed(records, [], None, None, None, None, tmp_path) == (None, None)
    assert plan.call_count == 2
    search.assert_not_called()
    attempt = json.loads((tmp_path / 'followup-attempt-1.json').read_text())
    assert attempt == {'status': 'INVALID_PLAN', 'reason': 'invalid query'}
