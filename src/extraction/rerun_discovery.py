"""Run cross-source discovery and compare its assessment with a completed run."""

import argparse
from collections import defaultdict
from hashlib import sha256
from html import escape
import json
from os.path import relpath
from pathlib import Path
from urllib.parse import quote

from jsonschema import ValidationError

from src.extraction import cross_source_discovery

_SIGNALS = {
    'budget': 'budget_or_willingness_to_pay',
    'actual_payment': 'actual_payment',
}
_STATES = {'yes': '확인', 'no': '해당 없음', 'unknown': '미확인'}


def _load_run(directory):
    outcome = json.loads((directory / 'result.json').read_text(encoding='utf-8'))
    if outcome['status'] != 'REVIEW_COMPLETE':
        raise ValueError(f'Expected a completed cross-source run: {directory}')
    assessment = json.loads((directory / 'assessment.json').read_text(encoding='utf-8'))
    intake = (directory / 'intake.json').read_bytes()
    records = json.loads(intake)['records']
    if (assessment['status'] != 'REVIEW_QUEUE'
            or assessment['input_sha256']['intake'] != sha256(intake).hexdigest()
            or assessment['decision_counts'] != outcome['decision_counts']
            or assessment['documents'] != outcome['documents'] or len(records) != outcome['documents']):
        raise ValueError(f'Assessment does not match its run metadata and intake: {directory}')

    # A source can contribute multiple tasks, and group IDs can change between runs.
    sources = {(row['id'], row['url']): row for row in records if row['role'] != 'alternative'}
    observations = defaultdict(lambda: {name: [] for name in _SIGNALS})
    for candidate in assessment['candidates']:
        for ref in candidate['references']:
            if ref['role'] == 'alternative':
                continue
            key = (ref['source_id'], ref['url'])
            if key not in sources:
                raise ValueError(f'Assessment reference is missing from its intake: {ref["source_id"]}')
            for name, field in _SIGNALS.items():
                signal = ref['economic_signals'][field]
                if signal['state'] not in _STATES:
                    raise ValueError(f'Invalid economic signal state: {signal["state"]}')
                value = {'state': signal['state'], 'quote': signal['quote']}
                if value not in observations[key][name]:
                    observations[key][name].append(value)
    for signals in observations.values():
        for values in signals.values():
            values.sort(key=lambda item: (item['state'], item['quote'] or ''))
    return assessment, sources, observations


def _compare(previous, current):
    before, before_sources, before_signals = previous
    after, after_sources, after_signals = current
    rows = []
    for source_id, url in sorted(before_sources.keys() | after_sources.keys()):
        key = (source_id, url)
        rows.append({
            'source_id': source_id,
            'url': url,
            'in_before': key in before_sources,
            'in_after': key in after_sources,
            **{
                name: {
                    'before': before_signals.get(key, {}).get(name, []),
                    'after': after_signals.get(key, {}).get(name, []),
                } for name in _SIGNALS
            },
        })
    return {
        'before': {key: before[key] for key in ('as_of', 'documents', 'decision_counts', 'input_sha256')},
        'after': {key: after[key] for key in ('as_of', 'documents', 'decision_counts', 'input_sha256')},
        'sources': rows,
    }


def _cell(value):
    return escape(value).replace('|', '&#124;').replace('\r', ' ').replace('\n', ' ')


def _display(row, field, side):
    if not row['in_' + side]:
        return '입력 없음'
    signals = row[field][side]
    if not signals:
        return '후보에 포함되지 않음'
    return ', '.join(
        f'{_STATES[signal["state"]]} ({_cell(signal["quote"])})'
        if signal['quote'] else _STATES[signal['state']]
        for signal in signals
    )


def _render(report, previous, output):
    before_link = quote(relpath(previous.resolve() / 'assessment.json', output.resolve()))
    lines = [
        '# 후보 판정 전후 비교', '',
        f'[이전 판정]({before_link}) · [새 판정](assessment.json) · [새 검토 보고서](review.md)',
        '',
    ]
    for label, side in (('이전', 'before'), ('새 실행', 'after')):
        run = report[side]
        decisions = ', '.join(f'{key} {count}건' for key, count in sorted(run['decision_counts'].items()))
        lines.append(f'- {label} · {run["as_of"]} 기준 · 입력 {run["documents"]}건 · {decisions or "후보 없음"}')
    lines.extend([
        '', '출처 ID와 URL이 같은 자료를 비교한다. 한 출처에 여러 작업이 있으면 서로 다른 신호를 함께 표시한다.',
        '', '| 출처 | 공고 예산 또는 지불 의향 · 이전 → 이후 | 실제 결제 · 이전 → 이후 |',
        '| --- | --- | --- |',
    ])
    for row in report['sources']:
        budget = ' → '.join(_display(row, 'budget', side) for side in ('before', 'after'))
        payment = ' → '.join(_display(row, 'actual_payment', side) for side in ('before', 'after'))
        lines.append(f'| {_cell(row["source_id"])} | {budget} | {payment} |')
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='Cross-source input packet')
    parser.add_argument('--previous', type=Path, required=True, help='Completed cross-source run directory')
    parser.add_argument('--out-dir', type=Path, required=True, help='New run and comparison directory')
    reuse = parser.add_mutually_exclusive_group()
    reuse.add_argument('--v2-result', type=Path, help='Completed V2 result for the same input')
    reuse.add_argument('--resume-from', type=Path, help='Interrupted V2 directory for the same input, including a stopped worker with a checkpoint')
    args = parser.parse_args(argv)
    try:
        previous = _load_run(args.previous)
        spec = json.loads(args.input.read_text(encoding='utf-8'))
        outcome = cross_source_discovery.run(spec, args.out_dir, resume_from=args.resume_from, v2_result=args.v2_result)
        if outcome['status'] != 'REVIEW_COMPLETE':
            print(json.dumps(outcome, ensure_ascii=False))
            return 1
        report = _compare(previous, _load_run(args.out_dir))
        markdown = _render(report, args.previous, args.out_dir)
        with (args.out_dir / 'comparison.md').open('x', encoding='utf-8') as handle:
            handle.write(markdown)
        with (args.out_dir / 'comparison.json').open('x', encoding='utf-8') as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
    except (KeyError, OSError, TypeError, ValueError, ValidationError) as error:
        parser.error(str(error))
    print(json.dumps({**outcome, 'comparison': str(args.out_dir / 'comparison.md')}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
