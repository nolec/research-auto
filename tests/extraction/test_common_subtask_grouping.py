from copy import deepcopy

import pytest


def task(key, source, description):
    return {'id': key, 'source_id': source, 'description': description, 'evidence': description}


def group(name, members):
    return {'name': name, 'members': members, 'delivery_mode': 'UNCLEAR',
            'delivery_reason': '공고별 수행 조건 확인 필요'}


def test_comparison_preserves_tasks_and_only_changes_grouping():
    from src.extraction import common_subtask_grouping as comparison

    tasks = [task('a', 'notice-1', '공공기관 통역, 현장 방문 포함'),
             task('b', 'notice-2', '공공기관 통역, 긴급 대응 포함'),
             task('c', 'notice-2', '공공기관 서면 번역')]
    original = deepcopy(tasks)
    baseline = [{'task_members': [t['id']]} for t in tasks]
    pairs = [('a', 'b', 'same'), ('a', 'c', 'different'), ('b', 'c', 'different')]

    def call(stage, received, prompt, schema):
        assert stage == 'groups' and received == original
        assert prompt.startswith(comparison.pilot.GROUP_PROMPT)
        assert prompt != comparison.pilot.GROUP_PROMPT and schema == comparison.pilot.GROUP_SCHEMA
        return {'document_id': stage, 'groups': [group('공공기관 통역', ['a', 'b']), group('서면 번역', ['c'])]}

    result = comparison.compare(tasks, baseline, pairs, call)
    assert result['gate'] == 'PASS_DEVELOPMENT_ONLY'
    assert result['baseline']['missed_merges'] == 1
    assert result['variant']['true_merges'] == 1 and result['variant']['false_merges'] == 0
    assert result['tasks'] == tasks == original
    assert result['groups'][0]['members'] == ['notice-1', 'notice-2']


def test_regression_gate_rejects_a_false_merge_and_checks_same_source():
    from src.extraction import common_subtask_grouping as comparison

    tasks = [task('a', 'notice-1', '통역'), task('b', 'notice-2', '서면 번역')]
    baseline = [{'task_members': ['a']}, {'task_members': ['b']}]
    pairs = [('a', 'b', 'different')]

    def call(stage, received, prompt, schema):
        return {'document_id': stage, 'groups': [group('언어 서비스', ['a', 'b'])]}

    result = comparison.compare(tasks, baseline, pairs, call)
    assert result['gate'] == 'FAIL' and result['variant']['false_merges'] == 1
    with pytest.raises(ValueError, match='one source'):
        comparison.compare([tasks[0], {**tasks[1], 'source_id': 'notice-1'}], baseline, pairs, call)


def test_comparison_rejects_unknown_control_before_call():
    from src.extraction import common_subtask_grouping as comparison

    with pytest.raises(ValueError, match='reference pair'):
        comparison.compare([task('a', 'n', '통역')], [{'task_members': ['a']}], [('a', 'b', 'same')], None)


def test_pairwise_repair_requires_evidence_from_both_members():
    from src.extraction import common_subtask_grouping as comparison

    tasks = [task('a', 'notice-1', '통역, 현장 방문 포함'),
             task('b', 'notice-2', '통역, 긴급 대응 포함'),
             task('c', 'notice-3', '전문 법률 문서 번역')]
    baseline = [
        {'task_members': [t['id']], 'members': [t['source_id']], 'name': t['description'],
         'delivery_hypothesis': {'mode': 'UNCLEAR', 'reason': t['description']}}
        for t in tasks
    ]
    pairs = [('a', 'b', 'same'), ('a', 'c', 'different')]

    def call(stage, items, prompt, schema):
        assert all(set(item) == {'left', 'right'} for item in items)
        return {'document_id': stage, 'pairs': [
            {'left': 'a', 'right': 'b', 'relation': 'same', 'shared_task': '통역',
             'left_quote': '통역', 'right_quote': '통역'},
            {'left': 'a', 'right': 'c', 'relation': 'different', 'shared_task': None,
             'left_quote': None, 'right_quote': None},
        ]}

    result = comparison.compare_pairs(tasks, baseline, pairs, call)
    assert result['gate'] == 'PASS_DEVELOPMENT_ONLY'
    assert result['groups'][0]['task_members'] == ['a', 'b']
    assert [e['reason'] for e in result['groups'][0]['member_delivery']] == [t['description'] for t in tasks[:2]]
    assert result['groups'][1] == baseline[2]

    def fabricated(stage, items, prompt, schema):
        result = call(stage, items, prompt, schema)
        result['pairs'][0]['right_quote'] = '근거 없음'
        return result

    with pytest.raises(ValueError, match='unsupported pair evidence'):
        comparison.compare_pairs(tasks, baseline, pairs, fabricated)
