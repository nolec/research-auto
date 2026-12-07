"""Screen reviewed Korean-market sources and pass them to the existing V2 assessment."""

from datetime import date, timedelta
import json

from src.extraction import cross_source_discovery as cross


_DOMESTIC_DOMAINS = (
    'wishket.com', 'sellermoim.com', 'wanted.co.kr', 'soomgo.com', 'zighang.com',
    'zitt.me', 'g2b.go.kr', 'helloworld.kurly.com', 'techblog.musinsa.com',
    'naver.com', 'alba.co.kr', 'fmkorea.com', 'dcinside.com', 'quasarzone.com',
)
_OVERSEAS_DOMAINS = (
    'stackexchange.com', 'stackoverflow.com', 'superuser.com', 'askubuntu.com',
    'ted.europa.eu', 'freelancer.com', 'upwork.com',
)


def _in_domains(host, domains):
    return any(host == domain or host.endswith('.' + domain) for domain in domains)


def market_status(host, declared):
    if _in_domains(host, _OVERSEAS_DOMAINS) or declared == 'overseas':
        return 'OVERSEAS'
    if declared == 'domestic' or declared is None and _in_domains(host, _DOMESTIC_DOMAINS):
        return 'DOMESTIC'
    return 'UNCONFIRMED'


def run(as_of, root, input_path, *, lookback_days=90):
    if type(lookback_days) is not int or lookback_days < 1:
        raise ValueError('lookback_days must be a positive integer')
    source_packet = json.loads(input_path.read_text(encoding='utf-8'))
    cross.prepare(source_packet)
    start = as_of - timedelta(days=lookback_days - 1)
    records, skipped = [], []
    for row in source_packet['records']:
        host = cross.canonical(row['url'])[0]
        market = market_status(host, row.get('market'))
        if market == 'OVERSEAS':
            raise ValueError(f'An overseas source cannot enter the domestic run: {row["id"]}')
        if market != 'DOMESTIC':
            raise ValueError(f'Confirm the domestic market for source {row["id"]}')
        published = row.get('published_date')
        if published is not None and not start <= date.fromisoformat(published) <= as_of:
            skipped.append(row['id'])
        else:
            records.append(row)

    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    window = [start.isoformat(), as_of.isoformat()]
    result = {'market': 'domestic', 'collection': 'reviewed_packet', 'window': window,
              'seed_sources': len(records), 'status': 'NO_SEED_SOURCES'}
    cross.v2.cli._private_create(root / 'seed.json', {
        'market': 'domestic', 'input': str(input_path.resolve()), 'records': records,
        'out_of_window': skipped,
    })
    if records:
        packet = {**source_packet, 'market': 'domestic', 'as_of': window[-1], 'records': records}
        if 'evidence' in packet:
            ids = {row['id'] for row in records}
            packet['evidence'] = [row for row in packet['evidence'] if row['document_id'] in ids]
        cross.v2.cli._private_create(root / 'packet.json', packet)
        result.update(cross.run(packet, root / 'v2'))
    cross.v2.cli._private_create(root / 'result.json', result)
    return result
