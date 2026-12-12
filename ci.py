# R3.2 future CI adapter. Never invoke --apply before explicit creation/deploy authorization.
# Unknown: actual GitHub permissions, Wrangler version receipt and real publication data approval.
# Follow-up: install pinned lockfile, restore exact vendor and finish native tests.
# Risks: stale subscription snapshot, ambiguous deployment, concurrent personal writes.
"""Single refresh/publish CI entry, with explicit future activation."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlsplit
from coordinate import run_cycle
from generate import local_fetch, parse_feed, ATOM

ROOT = Path(__file__).resolve().parent
WORKER = 'rss-gateway'
REFRESH_PATHS = frozenset(('feeds', 'index.json', 'state/refresh.json'))
PUBLICATION_PATH = 'state/publication.json'


def validate_origin(value):
    u = urlsplit(value)
    if (u.scheme != 'https' or not u.hostname or u.username is not None or u.password is not None
            or u.path not in ('', '/') or u.query or u.fragment
            or not u.hostname.startswith(WORKER + '.') or not u.hostname.endswith('.workers.dev')):
        raise ValueError('INDEPENDENT_WORKERS_DEV_ORIGIN_REQUIRED')
    return value.rstrip('/')


def parse_receipt(output, exit_code, worker, origin):
    """Use documented Wrangler NDJSON deploy records, never terminal text."""
    if exit_code != 0:
        raise ValueError('DEPLOY_UNCONFIRMED')
    records = [json.loads(line) for line in output.splitlines() if line.strip()]
    deploys = [r for r in records if r.get('type') == 'deploy']
    if len(deploys) != 1 or any(r.get('type') == 'command-failed' for r in records):
        raise ValueError('DEPLOY_UNCONFIRMED')
    event = deploys[0]
    if (event.get('version') != 1 or event.get('worker_name') != worker
            or event.get('worker_name_overridden') is True
            or not isinstance(event.get('version_id'), str) or not event['version_id']
            or not isinstance(event.get('targets'), list)
            or not any(isinstance(t, str) and t.rstrip('/') == origin for t in event['targets'])):
        raise ValueError('DEPLOY_TARGET_OR_VERSION_UNCONFIRMED')
    return {'confirmed': True, 'transport': 'wrangler', 'version_id': event['version_id']}


def check_self_links(dist, origin):
    index = json.loads((dist/'reader/index.json').read_text(encoding='utf-8'))
    for feed in index['feeds']:
        if feed['path'] is None:
            continue
        path = feed['path']
        root = parse_feed((dist/'reader'/path).read_bytes(), Path(path).parent.name)
        parent = root if Path(path).parent.name == 'atom' else root.find('channel')
        urls = [n.get('href') for n in parent.findall(ATOM+'link') if n.get('rel') == 'self']
        if urls != [origin+'/reader/'+path]:
            raise ValueError('SELF_LINK_REQUIRES_REFRESH_OR_AUTHORIZED_MIGRATION')


def git_persist(data, paths, protected=(), *, run=subprocess.run):
    """Future isolated checkout only. Never stage subscription or personal files."""
    allowed = set(paths)
    if not allowed or not (allowed <= REFRESH_PATHS or allowed == {PUBLICATION_PATH}):
        raise ValueError('UNAUTHORIZED_DATA_PATH')
    if set(protected) - {'subscriptions.json'}:
        raise ValueError('INVALID_PROTECTED_PATH')
    def git(*args, check=True):
        return run(['git', '-C', str(data), *args], check=check, capture_output=True, text=True)
    if git('branch', '--show-current').stdout.strip() != 'main':
        raise ValueError('DATA_MAIN_REQUIRED')
    if git('diff', '--cached', '--name-only').stdout.strip():
        raise ValueError('UNEXPECTED_STAGED_CHANGES')
    base = git('rev-parse', 'HEAD').stdout.strip()
    git('fetch', 'origin', 'main')
    remote = git('rev-parse', 'origin/main').stdout.strip()
    if git('merge-base', '--is-ancestor', base, remote, check=False).returncode != 0:
        raise ValueError('DATA_HISTORY_DIVERGED')
    if git('diff', '--quiet', base, remote, '--', *sorted(allowed | set(protected)), check=False).returncode != 0:
        raise ValueError('DATA_INPUT_CHANGED_RETRY_NEXT_RUN')
    # Include tracked deletions, but skip absent never-tracked paths on an empty data repo.
    selected = [p for p in paths if (data/p).exists() or git('ls-files', '--', p).stdout.strip()]
    if selected:
        git('add', '-A', '--', *selected)
    staged = git('diff', '--cached', '--name-only').stdout.splitlines()
    if any(not any(p == a or p.startswith(a+'/') for a in allowed) for p in staged):
        raise ValueError('UNEXPECTED_STAGED_CHANGES')
    if staged:
        git('commit', '-m', 'data: update RSS publication' if PUBLICATION_PATH in allowed else 'data: refresh RSS')
        if remote != base:
            try:
                git('rebase', remote)
            except subprocess.CalledProcessError:
                git('rebase', '--abort', check=False)
                raise
        # No force, no reset. A concurrent push failure stops; next run uses latest data.
        git('push', 'origin', 'HEAD:main')
    elif remote != base:
        git('merge', '--ff-only', remote)
    return bool(staged)


def publish_wrangler(dist, identity):
    """Actual provider adapter for a future authorized Actions invocation only."""
    origin = identity['public_origin']
    check_self_links(dist, origin)
    with tempfile.TemporaryDirectory(prefix='rss-wrangler-') as temp:
        temp = Path(temp)
        cfg = json.loads((ROOT/'worker/wrangler.jsonc').read_text(encoding='utf-8'))
        if cfg.get('name') != WORKER or cfg.get('routes') or cfg.get('route'):
            raise ValueError('UNEXPECTED_WORKER_TARGET')
        cfg['main'] = str(ROOT/'worker/index.mjs')
        cfg['assets']['directory'] = str(dist)
        config = temp/'wrangler.json'; config.write_text(json.dumps(cfg), encoding='utf-8')
        receipt = temp/'receipt.ndjson'
        env = dict(os.environ, WRANGLER_OUTPUT_FILE_PATH=str(receipt), WRANGLER_LOG_SANITIZE='true')
        result = subprocess.run(['npx', '--no-install', 'wrangler', 'deploy', '--config', str(config)], cwd=ROOT/'worker', env=env, check=False)
        return parse_receipt(receipt.read_text(encoding='utf-8') if receipt.is_file() else '', result.returncode, WORKER, origin)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('refresh', 'publish'))
    parser.add_argument('--reader', type=Path, required=True)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if not args.apply or os.environ.get('RSS_VNEXT_ENABLED') != 'true' or os.environ.get('GITHUB_REPOSITORY') != 'Grinch27/rss-generator':
        parser.error('Production adapter disabled; requires separately approved new Generator workflow')
    origin = validate_origin(os.environ['RSS_PUBLIC_ORIGIN'])
    reader, data = args.reader.resolve(), args.data.resolve()
    def revision(path):
        result = subprocess.run(['git','-C',str(path),'rev-parse','HEAD'],check=True,capture_output=True,text=True).stdout.strip()
        if not re.fullmatch(r'[a-f0-9]{40}', result):
            raise ValueError('INVALID_REVISION')
        return result
    reader_revision = revision(reader)
    if reader_revision != os.environ['RSS_READER_REVISION']:
        raise ValueError('READER_REVISION_MISMATCH')
    result = run_cycle(args.mode, reader=reader, data=data, reader_revision=reader_revision,
                       generator_revision=revision(ROOT), publisher=publish_wrangler,
                       fetcher=lambda route: local_fetch('http://127.0.0.1:1200', route), require_vendor=True,
                       persist=lambda paths, protected: git_persist(data, paths, protected),
                       target={'worker_name': WORKER, 'public_origin': origin})
    print(json.dumps({'status':result['status']}))
    return 0 if result['status'] in ('UNCHANGED','PUBLISHED') else 1


if __name__ == '__main__':
    raise SystemExit(main())
