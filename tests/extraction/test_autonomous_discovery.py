from datetime import datetime, timezone
import json
from types import SimpleNamespace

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
                items = [first, new, stale] if kwargs.get('search') else [first]
            return SimpleNamespace(page=SimpleNamespace(items=items, quota_remaining=200, backoff=None))

    class Ted:
        def fetch_notices(self, **kwargs):
            return SimpleNamespace(page=SimpleNamespace(notices=[]))

    def plan(stage, items, prompt, schema):
        assert stage == 'followup-plan'
        assert items[0]['id'] == 'stackexchange:graphicdesign:1'
        return {'document_id': stage, 'candidate': {
            'task': 'Align printable labels', 'site': 'graphicdesign', 'queries': ['printable labels'],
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
    monkeypatch.setattr(discovery.cross.v2, '_call', plan)
    monkeypatch.setattr(discovery.cross, 'run', assess)
    root = tmp_path / 'run'
    assert discovery.main(['--as-of', '2026-12-06', '--out-dir', str(root)]) == 0
    followups = [row for row in calls if row.get('search')]
    assert [row['search'] for row in followups] == ['printable labels']
    assert all(row['published_after'] == '2026-09-08T00:00:00Z' for row in calls)
    result = json.loads((root / 'result.json').read_text())
    assert result['matched_followup'] == {'group-001': ['stackexchange:graphicdesign:2']}
    assert result['decision_counts'] == {'HOLD': 1}
    selected = json.loads((root / 'plan.json').read_text())['candidate']
    assert selected['support'][0]['excerpt'] == 'I need consistent alignment for printable labels in a template.'


@pytest.mark.parametrize(('source_id', 'queries', 'reason'), [
    ('fabricated', ['printable labels'], 'collected seed sources'),
    ('seed', ['printable labels', 'Printable Labels'], 'distinct'),
    ('seed', ['labels OR "anything"'], 'plain task keywords'),
])
def test_rejects_ungrounded_or_invalid_followup_plan(source_id, queries, reason):
    from src.extraction import autonomous_discovery as discovery

    rows = [{'id': 'seed', 'role': 'user', 'arm': 'graphicdesign', 'summary': 'I need to align printable labels.',
             'excerpt': 'I need to align printable labels.'}]

    def call(stage, *_):
        return {'document_id': stage, 'candidate': {
            'task': 'Align printable labels', 'site': 'graphicdesign', 'queries': queries,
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
