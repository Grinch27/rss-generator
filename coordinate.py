# R3.2 shared local/CI coordination candidate; external adapters require separate authorization.
# Unknown: live provider receipt, transport and concurrent Git writes.
# Follow-up: activate and validate external adapters only after separate approval.
# Risks: failed or ambiguous receipt must never advance the last-success identity.
"""Run refresh/publish with explicit publisher and optional CI persistence."""
import json
from pathlib import Path
import tempfile
from generate import refresh, now, read_json
from publish import stage


def save_record(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     prefix='.publication-', delete=False) as f:
        pending = Path(f.name)
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def run_cycle(mode, *, reader, data, reader_revision, generator_revision,
              publisher, fetcher=None, require_vendor=False, persist=None, target=None):
    if mode not in ('refresh', 'publish'):
        raise ValueError('INVALID_MODE')
    if not all(isinstance(r, str) and r for r in (reader_revision, generator_revision)):
        raise ValueError('MISSING_REVISION')
    # Production adapter is explicit; synthetic tests retain their isolated record.
    transport = 'wrangler' if target else 'synthetic'
    if target and (persist is None or not require_vendor):
        raise ValueError('PRODUCTION_REQUIRES_PERSISTENCE_AND_VENDOR')
    if mode == 'refresh':
        if fetcher is None:
            raise ValueError('FETCHER_REQUIRED')
        result = refresh(data, fetcher, public_origin=target['public_origin']) if target else refresh(data, fetcher)
        if persist:
            paths = ('feeds', 'index.json', 'state/refresh.json') if result['publishable'] else ('state/refresh.json',)
            persist(paths, ('subscriptions.json',))
        if not result['publishable']:
            return {'status': 'BLOCKED', 'refresh': result}
    # The caller owns the source checkout. Never use the entire Data HEAD.
    index = read_json(data/'index.json', None)
    if not index or not index.get('snapshot_id'):
        raise ValueError('MISSING_SNAPSHOT')
    identity = {'snapshot_id': index['snapshot_id'], 'reader_revision': reader_revision,
                'generator_revision': generator_revision}
    if target:
        identity.update(target)
    path = data/'state'/('publication.json' if target else 'local-publication.json')
    previous = read_json(path, {})
    if previous.get('confirmed') is True and previous.get('transport') == transport and all(previous.get(k) == v for k, v in identity.items()):
        return {'status': 'UNCHANGED', 'identity': identity}
    with tempfile.TemporaryDirectory(prefix='rss-publish-') as td:
        dist = Path(td)/'dist'
        stage(reader, data, dist, require_vendor=require_vendor)
        try:
            receipt = publisher(dist, identity)
        except Exception:
            # The real production result would be unknown; do not claim rollback.
            return {'status': 'PUBLISH_UNCONFIRMED', 'identity': identity}
        if (not isinstance(receipt, dict) or receipt.get('confirmed') is not True
                or receipt.get('transport') != transport
                or not isinstance(receipt.get('version_id'), str) or not receipt['version_id']):
            return {'status': 'PUBLISH_UNCONFIRMED', 'identity': identity}
        record = {**identity, 'confirmed': True, 'transport': transport,
                  'version_id': receipt['version_id'], 'deployed_at': now()}
        save_record(path, record)
        if persist:
            persist(('state/publication.json',), ())
    return {'status': 'PUBLISHED' if target else 'PUBLISHED_FIXTURE', 'identity': identity}
