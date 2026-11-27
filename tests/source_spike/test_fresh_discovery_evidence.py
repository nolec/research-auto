from copy import deepcopy

import pytest


def test_ted_keeps_scope_delivery_and_typed_estimate():
    from src.source_spike.fresh_discovery_evidence import enrich_ted

    record = {
        'id': 'ted:notice-1', 'url': 'https://ted.europa.eu/en/notice/-/detail/123456-2026',
        'source_procedure_id': 'proc-1', 'excerpt': 'Provide interpretation services.',
        'title_excerpt': 'Interpretation services', 'role': 'buyer', 'budget': None,
    }
    notice = {
        'publication-number': '123456-2026', 'notice-identifier': 'notice-1',
        'procedure-identifier': 'proc-1', 'form-type': 'competition',
        'description-proc': {'eng': 'Provide interpretation services.'},
        'description-lot': {'eng': ['Provide written translation. Contact audit@example.com.']},
        'place-of-performance-addtional-lot': {'eng': ['Remote except for exceptional on-site visits.']},
        'estimated-value-proc': '6000000', 'estimated-value-cur-proc': 'NOK',
    }
    original = deepcopy(record)
    enriched = enrich_ted(record, notice)
    assert record == original and enriched['budget'] is None
    assert 'Provide written translation.' in enriched['summary']
    assert 'Remote except for exceptional on-site visits.' in enriched['summary']
    assert 'audit@example.com' not in enriched['summary']
    assert enriched['source_evidence']['estimate'] == {
        'amount': '6000000', 'currency': 'NOK', 'stage': 'PROCUREMENT_ESTIMATE',
        'field': 'estimated-value-proc', 'url': record['url'],
    }
    assert {s['field'] for s in enriched['source_evidence']['sections']} == {
        'description-proc', 'description-lot', 'place-of-performance-addtional-lot',
    }
    assert not enrich_ted(record, {**notice, 'estimated-value-proc': '0'})['source_evidence']['estimate']
    with pytest.raises(ValueError, match='identity'):
        enrich_ted(record, {**notice, 'procedure-identifier': 'another-proc'})


def test_stack_answer_is_kept_without_claiming_resolution():
    from src.source_spike.fresh_discovery_evidence import enrich_question

    record = {
        'id': 'stackexchange:graphicdesign:44', 'role': 'user',
        'url': 'https://graphicdesign.stackexchange.com/questions/44',
        'excerpt': 'Export failed.', 'title_excerpt': 'Book export', 'kind': 'archived_summary',
    }
    question = {
        'title': 'Book export', 'body': 'Export failed.',
        'answers': [{'accepted': True, 'body': 'Try exporting a single large page.'}],
    }
    enriched = enrich_question(record, 'graphicdesign', '44', question)
    assert enriched['kind'] == 'archived_summary' and 'followup' not in enriched
    assert 'Try exporting' not in enriched['summary']
    answer, = enriched['source_evidence']['responses']
    assert answer['status'] == 'ACCEPTED_ANSWER' and answer['observed_outcome'] == 'UNKNOWN'
    assert answer['text'] == 'Try exporting a single large page.' and answer['url'] == record['url']
    with pytest.raises(ValueError, match='excerpt'):
        enrich_question(record, 'graphicdesign', '44', {**question, 'body': 'A completely changed source.'})


def test_selected_candidates_use_one_record_per_source_in_original_order():
    from src.source_spike.fresh_discovery_evidence import select_records

    first, second, third = ({'id': x} for x in ('a', 'b', 'c'))
    analysis = {'candidates': [
        {'id': 'group-01', 'references': [{'source_id': 'b'}, {'source_id': 'a'}]},
        {'id': 'group-02', 'references': [{'source_id': 'b'}]},
    ]}
    assert select_records([first, second, third], analysis, ['group-02', 'group-01']) == [first, second]
    with pytest.raises(ValueError, match='candidate'):
        select_records([first, second], analysis, ['unavailable'])
