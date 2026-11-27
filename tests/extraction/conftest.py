import json

import pytest


@pytest.fixture
def solution_gap_manifests(tmp_path, monkeypatch):
    from src.extraction import solution_gap_holdout as v1
    from src.extraction import solution_gap_holdout_v2 as v2

    followups = {
        'RESOLVED': 'I changed the query and the missing rows came back.',
        'PERSISTING': 'I changed the query and the same rows are still missing.',
        'PAID_PERSISTING': 'I paid for a repair and the same rows are still missing.',
        'ADJACENT': 'A different report was updated.',
        'UNKNOWN': 'I have not tried to repair the query yet.',
    }

    def write_manifest(name, prefix, labels):
        cases = []
        for index, label in enumerate(labels, 1):
            case_id = f'{prefix}{index:02}'
            cases.append({
                'id': case_id, 'source_id': f'fixture:{case_id}',
                'source_url': f'https://platform{index % 3}.example.test/{case_id}',
                'scope': 'Update the recurring report.', 'problem': 'The report omitted some rows.',
                'followup': followups[label], 'context': 'Synthetic report case.',
                'label': label, 'rationale': 'Synthetic reference label.',
            })
        path = tmp_path / name
        path.write_text(json.dumps({'as_of': '2026-11-24', 'label_type': v1.LABEL_TYPE, 'cases': cases}),
                        encoding='utf-8')
        return path

    labels = list(followups)
    regression = labels * 3 + ['RESOLVED', 'PERSISTING', 'PAID_PERSISTING']
    fresh = labels * 2 + ['RESOLVED', 'PERSISTING', 'ADJACENT', 'UNKNOWN', 'UNKNOWN']
    monkeypatch.setattr(v1, 'MANIFEST', write_manifest('regression.json', 'h', regression))
    monkeypatch.setattr(v2, 'MANIFEST', write_manifest('fresh.json', 'f', fresh))
