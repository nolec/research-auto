"""Compare archived and enriched inputs for the same public discovery sources.

Use the original intake and analysis receipts plus official TED Search JSON and
Stack Exchange questions grouped by site and ID. Each question contains plain
text body and answers with body/accepted fields. The optional group replay uses
the existing V2 task and group contracts. It does not score opportunities.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re

from src.extraction import integrated_discovery_pilot as pilot
from src.source_spike import fresh_integrated_discovery as fresh
from src.source_spike.ted_contact_redaction import redact_contacts


TEXT_LIMIT = 12000
TED_FIELDS = ('description-proc', 'description-lot', 'place-of-performance-add-proc',
              'place-of-performance-addtional-lot')  # The last name is the TED API alias.


def select_records(records, analysis, candidate_ids):
    candidates = {card['id']: card for card in analysis['candidates']}
    if not candidate_ids or set(candidate_ids) - candidates.keys():
        raise ValueError('missing or unknown candidate ID')
    referenced = {ref['source_id'] for key in candidate_ids for ref in candidates[key]['references']}
    selected = [record for record in records if record['id'] in referenced]
    if not referenced or len(selected) != len(referenced) or {r['id'] for r in selected} != referenced:
        raise ValueError('candidate references missing or duplicate sources')
    return selected


def _texts(value):
    if isinstance(value, dict):
        languages = dict(sorted(value.items()))
        value = languages.get('eng') or languages.get('en') or next(iter(languages.values()), None)
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(text, str) for text in value):
        return value
    return []


def _section(url, field, raw, limit=TEXT_LIMIT):
    clean = ' '.join(raw.split())
    # A terminal sentence period is not part of the address.
    clean = re.sub(r'\S+@\S+\.(?=\s|$)', lambda match: redact_contacts(match[0][:-1]).text + '.', clean)
    clean = redact_contacts(clean).text
    text = clean if len(clean) <= limit else clean[:limit + 1].rsplit(' ', 1)[0][:limit]
    return {'field': field, 'url': url, 'text': text, 'truncated': len(clean) > len(text)}


def _with_evidence(record, sections, estimate=None, responses=()):
    return {**record, 'summary': '\n'.join([record['title_excerpt'], *(s['text'] for s in sections)]),
            'source_evidence': {'sections': sections, 'estimate': estimate, 'responses': list(responses)}}


def _check_excerpt(record, text):
    if not text or ' '.join(text.split()[:25]) != record['excerpt']:
        raise ValueError(f"source excerpt changed: {record['id']}")


def _estimate(notice, url):
    currency = notice.get('estimated-value-cur-proc')
    try:
        amount = Decimal(str(notice.get('estimated-value-proc')))
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount <= 0 or not re.fullmatch(r'[A-Z]{3}', str(currency)):
        return None
    return {'amount': str(amount), 'currency': currency, 'stage': 'PROCUREMENT_ESTIMATE',
            'field': 'estimated-value-proc', 'url': url}


def enrich_ted(record, notice):
    url = record['url']
    if (record['role'] != 'buyer' or notice.get('form-type') != 'competition'
            or record['id'] != f"ted:{notice.get('notice-identifier')}"
            or record['source_procedure_id'] != notice.get('procedure-identifier')
            or url != f"https://ted.europa.eu/en/notice/-/detail/{notice.get('publication-number')}"):
        raise ValueError(f"notice identity mismatch: {record['id']}")
    procedure = _texts(notice.get('description-proc'))
    _check_excerpt(record, procedure[0] if procedure else '')
    sections, seen = [], set()
    remaining = TEXT_LIMIT
    # Reserve room for performance conditions when a notice has many long lots.
    fields = (TED_FIELDS[0], *TED_FIELDS[2:], TED_FIELDS[1])
    for field in fields:
        for raw in _texts(notice.get(field)):
            if remaining <= 0:
                break
            normalized = ' '.join(raw.split())
            if normalized and normalized not in seen:
                seen.add(normalized)
                cap = 8000 if field == TED_FIELDS[0] else 2500
                section = _section(url, field, normalized, min(remaining, cap))
                sections.append(section)
                remaining -= len(section['text'])
    return _with_evidence(record, sections, _estimate(notice, url))


def enrich_question(record, site, question_id, question):
    url = record['url']
    if (record['role'] != 'user' or record['id'] != f'stackexchange:{site}:{question_id}'
            or url != f'https://{site}.stackexchange.com/questions/{question_id}'):
        raise ValueError(f"question identity mismatch: {record['id']}")
    body = question['body']
    _check_excerpt(record, body)
    responses = []
    for answer in question['answers'][:5]:
        section = _section(url, 'answer.body', answer['body'], 2000)
        if section['text']:
            responses.append({**section, 'status': 'ACCEPTED_ANSWER' if answer['accepted'] is True
                              else 'PROPOSED_ANSWER', 'observed_outcome': 'UNKNOWN'})
    return _with_evidence(record, [_section(url, 'question.body', body)], responses=responses)


def prepare(intake_path, analysis_path, ted_path, stack_path, candidate_ids):
    intake_raw = intake_path.read_bytes()
    intake = json.loads(intake_raw)
    analysis_raw = analysis_path.read_bytes()
    analysis = json.loads(analysis_raw)
    records = intake['records']
    if (fresh.digest(records) != intake['records_sha256']
            or sha256(intake_raw).hexdigest() != analysis['intake_sha256']
            or analysis['status'] != 'REPLAY_COMPLETE'):
        raise ValueError('baseline intake or analysis binding mismatch')
    baseline = select_records(records, analysis, candidate_ids)
    ted_raw, stack_raw = ted_path.read_bytes(), stack_path.read_bytes()
    notices = json.loads(ted_raw)['notices']
    ted = {row['publication-number']: row for row in notices}
    if len(ted) != len(notices):
        raise ValueError('duplicate TED publication in source export')
    stack = json.loads(stack_raw)
    enriched = []
    for record in baseline:
        parts = record['id'].split(':')
        if parts[0] == 'ted':
            enriched.append(enrich_ted(record, ted[record['url'].rsplit('/', 1)[1]]))
        else:
            _, site, question_id = parts
            enriched.append(enrich_question(record, site, question_id, stack[site][question_id]))
    return {'candidate_ids': candidate_ids, 'original_documents': len(records),
            'baseline': baseline, 'enriched': enriched, 'engine': analysis['engine'],
            'input_sha256': {key: sha256(raw).hexdigest() for key, raw in
                             zip(('intake', 'analysis', 'ted', 'stack'),
                                 (intake_raw, analysis_raw, ted_raw, stack_raw), strict=True)}}


def replay_groups(records):
    """Use V2's unchanged task and group prompts, schemas and projectors."""
    fields = ('id', 'role', 'kind', 'summary', 'context')
    if len(records) > pilot.TASK_BATCH_SIZE:
        raise ValueError(f'group replay supports up to {pilot.TASK_BATCH_SIZE} paired records')
    inputs = [{k: r[k] for k in fields if k in r} for r in records]
    result = pilot._call('tasks', inputs, pilot.TASK_PROMPT_V2, pilot.TASK_SCHEMA_V2)
    atoms = pilot.decompose(records, result['records'], version=2)
    roles = {r['id']: r['role'] for r in records}
    for atom in atoms:
        atom['role'] = roles[atom['source_id']]
    rows = pilot._call('groups', atoms, pilot.GROUP_PROMPT, pilot.GROUP_SCHEMA)['groups'] if atoms else []
    return {'tasks': atoms, 'groups': pilot._project_groups(atoms, rows)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('intake', 'analysis', 'ted', 'stack', 'output'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    parser.add_argument('--candidate', action='append', required=True)
    parser.add_argument('--replay', choices=('baseline', 'enriched', 'both'))
    args = parser.parse_args(argv)
    try:
        data = prepare(args.intake, args.analysis, args.ted, args.stack, args.candidate)
        if args.replay and data['engine'] != fresh.frozen_engine():
            raise ValueError('frozen V2 engine does not match the archived run')
        with args.output.open('x', encoding='utf-8') as stream:
            if args.replay:
                arms = ('baseline', 'enriched') if args.replay == 'both' else (args.replay,)
                with ThreadPoolExecutor(max_workers=len(arms)) as pool:
                    jobs = {arm: pool.submit(replay_groups, data[arm]) for arm in arms}
                    replay = {}
                    for arm, job in jobs.items():
                        try:
                            replay[arm] = {'status': 'COMPLETE', **job.result()}
                        except pilot.cli.CliContractError as error:
                            replay[arm] = {'status': 'INCOMPLETE', 'reason': str(error),
                                           'diagnostics': error.diagnostics}
                        except (ValueError, OSError, pilot.ValidationError) as error:
                            replay[arm] = {'status': 'INCOMPLETE', 'reason': str(error)}
                data['group_replay'] = replay
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    return int(any(arm['status'] != 'COMPLETE' for arm in data.get('group_replay', {}).values()))


if __name__ == '__main__':
    raise SystemExit(main())
