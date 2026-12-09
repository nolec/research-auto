def test_prepare_projects_validated_comparison_inputs_in_task_order():
    from src.extraction import grouping_scope

    atoms = [
        {'id': 'task-001', 'source_id': 'a', 'role': 'buyer', 'kind': 'archived_summary',
         'description': 'Join vector shapes in Illustrator', 'evidence': 'Join vector shapes'},
        {'id': 'task-002', 'source_id': 'b', 'role': 'user', 'kind': 'public_excerpt',
         'description': 'Join vector shapes in Inkscape', 'evidence': 'Join vector shapes'},
        {'id': 'task-003', 'source_id': 'c', 'role': 'user', 'kind': 'archived_summary',
         'description': 'Convert an SVG to one path', 'evidence': 'Convert an SVG'},
    ]
    sources = {
        'a': {'summary': 'Join vector shapes to draw their shared outline.'},
        'b': {'summary': 'Overlapping edges are visible.', 'followup': 'Join vector shapes.'},
        'c': {'summary': 'Convert an SVG to one path.'},
    }
    responses = {
        'task-001': {'id': 'task-001', 'operation': 'Join shapes', 'deliverable': 'Outer outline',
                     'requirements': [], 'case_conditions': ['Illustrator']},
        'task-002': {'id': 'task-002', 'operation': 'Join shapes', 'deliverable': 'Outer outline',
                     'requirements': [], 'case_conditions': ['Inkscape']},
        'task-003': {'id': 'task-003', 'operation': 'Combine paths', 'deliverable': 'Single path',
                     'requirements': ['SVG'], 'case_conditions': []},
    }
    batches = []

    def request(stage, items, _prompt, _schema, suffix, *, validate):
        batches.append((stage, suffix, items))
        response = {'document_id': stage, 'rows': [responses[row['id']] for row in reversed(items)]}
        validate(response)
        return response

    result = grouping_scope.prepare(atoms, sources, request, batch_size=2)

    assert [(stage, suffix) for stage, suffix, _ in batches] == [
        ('grouping-scope', '-01'), ('grouping-scope', '-02'),
    ]
    assert batches[0][2][1]['followup'] == 'Join vector shapes.'
    assert result == [
        {'id': 'task-001', 'source_id': 'a', 'role': 'buyer', 'kind': 'archived_summary',
         'operation': 'Join shapes', 'deliverable': 'Outer outline', 'requirements': []},
        {'id': 'task-002', 'source_id': 'b', 'role': 'user', 'kind': 'public_excerpt',
         'operation': 'Join shapes', 'deliverable': 'Outer outline', 'requirements': []},
        {'id': 'task-003', 'source_id': 'c', 'role': 'user', 'kind': 'archived_summary',
         'operation': 'Combine paths', 'deliverable': 'Single path', 'requirements': ['SVG']},
    ]
    assert atoms[0]['description'] == 'Join vector shapes in Illustrator'


def test_prepare_passes_source_context_to_clarify_the_extracted_deliverable():
    from src.extraction import grouping_scope

    atom = {
        'id': 'task-001', 'source_id': 'brief', 'role': 'user', 'kind': 'archived_summary',
        'description': 'Publish a daily AI briefing in Korean and English.',
        'evidence': 'Publish a daily AI briefing in Korean and English.',
    }
    source = {
        'summary': 'Publish a daily AI briefing in Korean and English.',
        'context': 'Each edition includes article summaries and links to the original articles.',
    }

    def request(stage, items, _prompt, _schema, _suffix, *, validate):
        assert items[0]['context'] == source['context']
        response = {'document_id': stage, 'rows': [{
            'id': atom['id'], 'operation': 'Select and summarize AI news',
            'deliverable': 'AI news briefing with source links',
            'requirements': [], 'case_conditions': ['Daily', 'Korean and English'],
        }]}
        validate(response)
        return response

    result, = grouping_scope.prepare([atom], {'brief': source}, request, batch_size=1)

    assert result['deliverable'] == 'AI news briefing with source links'
    assert result['requirements'] == []
    assert 'context' not in result
    assert 'case_conditions' not in result
