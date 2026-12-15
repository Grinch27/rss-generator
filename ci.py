# R5.2 local candidate: production remains disabled. No real credentials or data.
# Unknown: provider receipt and Access coverage on every published hostname.
# Follow-up: approve Access using synthetic data, then separately authorize production.
# Risks: public Actions logs, stale subscriptions, ambiguous deployments and concurrent writes.
"""Single refresh/publish CI entry, with explicit future activation."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlsplit
from generate import local_fetch, parse_feed, ATOM, refresh, now, read_json
from publish import READER_PATH, stage

ROOT = Path(__file__).resolve().parent
WORKER = 'rss-gateway'
# Do not enable before a separately authorized synthetic Access deployment is verified.
PRODUCTION_AVAILABLE = False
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
    """Parse Wrangler NDJSON. None requires a deployment without targets."""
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
            or (event['targets'] != [] if origin is None else
                not any(isinstance(t, str) and t.rstrip('/') == origin for t in event['targets']))):
        raise ValueError('DEPLOY_TARGET_OR_VERSION_UNCONFIRMED')
    return {'confirmed': True, 'transport': 'wrangler', 'version_id': event['version_id']}


def check_self_links(dist, origin, *, reader_path='reader'):
    index = json.loads((dist/reader_path/'index.json').read_text(encoding='utf-8'))
    for feed in index['feeds']:
        if feed['path'] is None:
            continue
        path = feed['path']
        root = parse_feed((dist/reader_path/path).read_bytes(), Path(path).parent.name)
        parent = root if Path(path).parent.name == 'atom' else root.find('channel')
        urls = [n.get('href') for n in parent.findall(ATOM+'link') if n.get('rel') == 'self']
        if urls != [origin+'/'+reader_path+'/'+path]:
            raise ValueError('SELF_LINK_REQUIRES_REFRESH_OR_AUTHORIZED_MIGRATION')


def git_persist(data, paths, protected=(), *, branch='main', run=subprocess.run):
    """Future isolated checkout only. Never stage subscription or personal files."""
    if branch not in ('main', 'r6a-acceptance'):
        raise ValueError('UNAUTHORIZED_DATA_BRANCH')
    allowed = set(paths)
    if branch == 'r6a-acceptance' and not allowed <= REFRESH_PATHS:
        raise ValueError('UNAUTHORIZED_ACCEPTANCE_PATH')
    if not allowed or not (allowed <= REFRESH_PATHS or allowed == {PUBLICATION_PATH}):
        raise ValueError('UNAUTHORIZED_DATA_PATH')
    if set(protected) - {'subscriptions.json'}:
        raise ValueError('INVALID_PROTECTED_PATH')
    def git(*args, check=True):
        env = dict(os.environ)
        token = env.pop('RSS_DATA_TOKEN', None)
        env.pop('CLOUDFLARE_API_TOKEN', None)
        env.pop('CLOUDFLARE_ACCOUNT_ID', None)
        if token and args[0] in ('fetch', 'push'):
            auth = base64.b64encode(('x-access-token:' + token).encode()).decode()
            env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.https://github.com/.extraheader',
                       GIT_CONFIG_VALUE_0='AUTHORIZATION: basic ' + auth, GIT_TERMINAL_PROMPT='0')
        if args[0] == 'commit':
            env.update(GIT_AUTHOR_NAME='rss-generator', GIT_AUTHOR_EMAIL='rss-generator@users.noreply.github.com',
                       GIT_COMMITTER_NAME='rss-generator', GIT_COMMITTER_EMAIL='rss-generator@users.noreply.github.com')
        return run(['git', '-C', str(data), *args], check=check, capture_output=True, text=True, env=env)
    if git('branch', '--show-current').stdout.strip() != branch:
        raise ValueError('DATA_BRANCH_REQUIRED')
    if git('diff', '--cached', '--name-only').stdout.strip():
        raise ValueError('UNEXPECTED_STAGED_CHANGES')
    base = git('rev-parse', 'HEAD').stdout.strip()
    git('fetch', 'origin', branch)
    remote = git('rev-parse', 'origin/'+branch).stdout.strip()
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
        git('push', 'origin', 'HEAD:refs/heads/'+branch)
    elif remote != base:
        git('merge', '--ff-only', remote)
    return bool(staged)


def publish_wrangler(dist, identity):
    """Actual provider adapter for a future authorized Actions invocation only."""
    if not PRODUCTION_AVAILABLE:
        raise ValueError('ACCESS_AND_DEPLOYMENT_APPROVAL_PENDING')
    origin = identity['public_origin']
    check_self_links(dist, origin, reader_path=READER_PATH)
    with tempfile.TemporaryDirectory(prefix='rss-wrangler-') as temp:
        temp = Path(temp)
        cfg = json.loads((ROOT/'worker/wrangler.jsonc').read_text(encoding='utf-8'))
        if (cfg.get('name') != WORKER or cfg.get('routes') or cfg.get('route')
                or cfg.get('workers_dev') is not True or cfg.get('preview_urls') is not False):
            raise ValueError('UNEXPECTED_WORKER_TARGET')
        if 'main' in cfg or set(cfg.get('assets', {})) - {'directory', 'not_found_handling'}:
            raise ValueError('STATIC_ASSETS_ONLY_REQUIRED')
        cfg['assets']['directory'] = str(dist)
        config = temp/'wrangler.json'; config.write_text(json.dumps(cfg), encoding='utf-8')
        receipt = temp/'receipt.ndjson'
        env = dict(os.environ, WRANGLER_OUTPUT_FILE_PATH=str(receipt), WRANGLER_LOG_SANITIZE='true')
        env.pop('RSS_DATA_TOKEN', None)
        result = subprocess.run(['npx', '--no-install', 'wrangler', 'deploy', '--config', str(config)], cwd=ROOT/'worker', env=env, check=False, capture_output=True, text=True)
        return parse_receipt(receipt.read_text(encoding='utf-8') if receipt.is_file() else '', result.returncode, WORKER, origin)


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
        identity['reader_path'] = READER_PATH
    path = data/'state'/('publication.json' if target else 'local-publication.json')
    previous = read_json(path, {})
    if previous.get('confirmed') is True and previous.get('transport') == transport and all(previous.get(k) == v for k, v in identity.items()):
        return {'status': 'UNCHANGED', 'identity': identity}
    with tempfile.TemporaryDirectory(prefix='rss-publish-') as td:
        dist = Path(td)/'dist'
        distributed = stage(reader, data, dist, require_vendor=require_vendor,
                            public_origin=target['public_origin'] if target else None)
        if target:
            identity['distribution_snapshot_id'] = distributed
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('refresh', 'publish'))
    parser.add_argument('--reader', type=Path, required=True)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if not args.apply or os.environ.get('RSS_VNEXT_ENABLED') != 'true' or os.environ.get('GITHUB_REPOSITORY') != 'Grinch27/rss-generator':
        parser.error('Production adapter disabled; requires separately approved new Generator workflow')
    # Access is not established by a private Git repository or by a boolean setting.
    # This candidate deliberately refuses all real execution until a separately approved
    # protected synthetic deployment proves Access and its alternate entry points.
    if not PRODUCTION_AVAILABLE:
        parser.error('R5.2 production unavailable: Access and deployment approval pending')
    origin = validate_origin(os.environ['RSS_PUBLIC_ORIGIN'])
    reader, data = args.reader.resolve(), args.data.resolve()
    def revision(path):
        env = dict(os.environ)
        for name in ('RSS_DATA_TOKEN', 'CLOUDFLARE_API_TOKEN', 'CLOUDFLARE_ACCOUNT_ID'):
            env.pop(name, None)
        result = subprocess.run(['git','-C',str(path),'rev-parse','HEAD'],check=True,capture_output=True,text=True,env=env).stdout.strip()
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
    try:
        raise SystemExit(main())
    except Exception:
        # Public Actions logs must never include routes, payloads or subprocess errors.
        print(json.dumps({'status': 'FAILED'}))
        raise SystemExit(1) from None
