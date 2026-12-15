# R6-D3-A: first deploy unchanged; separate fixed-version synthetic migration.
# Unknown: live token scope, protected redeployment and native asset behavior.
# Risk: non-atomic version check; never deploy outside an approved isolated run.
# Unknown: live Cloudflare permissions, upload/receipt and endpoint behavior.
# Risks: same-name Worker overwrite, accidental private content, incomplete deployment.
# Follow-up: confirm provider receipt and endpoint settings, then test Access separately.
"""Prepare and deploy the fixed R6-A synthetic snapshot, never production data."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.request import Request, urlopen

from ci import ROOT, WORKER, check_self_links, parse_receipt, validate_origin
from generate import ATOM, parse_feed, snapshot_id, write_json
from publish import READER_PATH, stage

SOURCE_SNAPSHOT = '5f6499819cc4e9650f41ea21979753a6043cc76858110e5915d6b239ab56a764'
SOURCE_FILES = {
    'feeds/atom/051f9f58e50796892831a3db73ab28fde1053609f1ee1607c1351b7199439c35.xml':
        'bdfc2f71712c4d08617ace02b78af015ad149f6b',
    'feeds/rss/985541ca563f122a600ebbe58efc0b202b1c6b5d5d486ba1ab55a8c412ec391e.xml':
        '2735df743d36b8ecc850d6615e900f45d14b99fc',
    'index.json': 'a32e25566d20faead61f00ffe9289b59e653b488',
    'state/refresh.json': '61645e5beed4e52aa6b3bc520149fd1d31610a8f',
}
MIGRATION_BASE = '625ada4768e319b5e9b6a3bcfdb0dfbc3aa44cda'
MIGRATION_WORKER_ID = 'a7043dbc92044d6980c58b6b642fdee0'
MIGRATION_DEPLOYMENT_ID = '596bcd32-25f8-4766-b0d6-fdf000670756'
MIGRATION_VERSION_ID = 'ea0acf32-65fb-4053-b5f5-d9e7f04dfe8e'
PHASE = 'initialize'


def require(condition, code):
    if not condition:
        raise ValueError(code)


def read_source(data, path):
    file = data / path
    require(file.is_file() and not file.is_symlink() and
            file.resolve().is_relative_to(data.resolve()), 'INVALID_SYNTHETIC_SOURCE')
    content = file.read_bytes()
    digest = hashlib.sha1(f'blob {len(content)}\0'.encode() + content).hexdigest()
    require(digest == SOURCE_FILES[path], 'SYNTHETIC_SOURCE_CHANGED')
    return content


def prepare(reader, data, work, origin, *, require_vendor=True, migrate=False):
    """Read only fixed source files and stage a new, origin-specific snapshot."""
    origin = validate_origin(origin)
    sources = {path: read_source(data, path) for path in SOURCE_FILES}
    index = json.loads(sources['index.json'])
    bodies = {f['path']: sources[f['path']] for f in index['feeds']}
    require(set(bodies) == set(SOURCE_FILES) - {'index.json', 'state/refresh.json'},
            'SYNTHETIC_FEED_SET_CHANGED')
    require(index['snapshot_id'] == SOURCE_SNAPSHOT == snapshot_id(index['feeds'], bodies),
            'SYNTHETIC_SNAPSHOT_CHANGED')
    if migrate:
        dist = work / 'dist'
        staged = stage(reader, data, dist, require_vendor=require_vendor, public_origin=origin)
        check_self_links(dist, origin, reader_path=READER_PATH)
        return dist, staged
    copy = work / 'data'
    for path, body in bodies.items():
        output = Path(path).parent.name
        root = parse_feed(body, output)
        parent = root if output == 'atom' else root.find('channel')
        old = 'https://example.invalid/reader/' + path
        links = [node.get('href') for node in parent.findall(ATOM + 'link')
                 if node.get('rel') == 'self']
        require(links == [old], 'SYNTHETIC_SELF_LINK_CHANGED')
        before = f'href="{old}"'.encode()
        after = f'href="{origin}/reader/{path}"'.encode()
        require(body.count(before) == 1, 'AMBIGUOUS_SELF_LINK')
        bodies[path] = body.replace(before, after, 1)
        target = copy / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(bodies[path])
    index['snapshot_id'] = snapshot_id(index['feeds'], bodies)
    write_json(copy / 'index.json', index)
    dist = work / 'dist'
    staged = stage(reader, copy, dist, require_vendor=require_vendor)
    require(staged == index['snapshot_id'], 'STAGED_SNAPSHOT_CHANGED')
    check_self_links(dist, origin)
    return dist, staged


def api_get(account, token, suffix):
    request = Request(f'https://api.cloudflare.com/client/v4/accounts/{account}/{suffix}',
                      headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json'})
    with urlopen(request, timeout=30) as response:
        payload = json.load(response)
    require(payload.get('success') is True, 'CLOUDFLARE_READ_FAILED')
    return payload


def resolve_origin(account, token, *, migrate=False):
    # First deployment rejects existing names; migration checks the fixed target separately.
    workers = api_get(account, token, 'workers/scripts')
    require(isinstance(workers.get('result'), list) and
            all(isinstance(w.get('id'), str) for w in workers['result']) and
            (workers.get('result_info') or {}).get('total_pages', 1) <= 1,
            'WORKER_LIST_UNCONFIRMED')
    if migrate:
        require(sum(w['id'] == WORKER for w in workers['result']) == 1,
                'MIGRATION_WORKER_NOT_FOUND')
    else:
        require(all(w['id'] != WORKER for w in workers['result']), 'WORKER_ALREADY_EXISTS')
    subdomain = api_get(account, token, 'workers/subdomain')['result']['subdomain']
    require(isinstance(subdomain, str) and
            re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', subdomain),
            'INVALID_WORKERS_SUBDOMAIN')
    return validate_origin(f'https://{WORKER}.{subdomain}.workers.dev')


def check_migration_target(account, token, *, version=MIGRATION_VERSION_ID, deployment=MIGRATION_DEPLOYMENT_ID):
    """Require the fixed Worker and the sole active approved version."""
    worker = api_get(account, token, f'workers/workers/{MIGRATION_WORKER_ID}')['result']
    require(worker.get('id') == MIGRATION_WORKER_ID and worker.get('name') == WORKER,
            'MIGRATION_WORKER_ID_MISMATCH')
    deployments = api_get(account, token, f'workers/scripts/{WORKER}/deployments')['result']['deployments']
    require(isinstance(deployments, list) and bool(deployments), 'MIGRATION_DEPLOYMENT_MISSING')
    if deployment is not None:
        require(len(deployments) == 1, 'MIGRATION_DEPLOYMENT_HISTORY_CHANGED')
    active = deployments[0]
    require((deployment is None or active.get('id') == deployment)
            and isinstance(active.get('id'), str) and bool(active['id'])
            and isinstance(active.get('versions'), list) and len(active['versions']) == 1
            and active['versions'][0].get('version_id') == version
            and active['versions'][0].get('percentage') == 100,
            'MIGRATION_ACTIVE_VERSION_MISMATCH')
    settings = api_get(account, token, f'workers/scripts/{WORKER}/subdomain')['result']
    require(settings.get('enabled') is True and settings.get('previews_enabled') is False,
            'MIGRATION_ENDPOINT_SETTINGS_MISMATCH')
    return active['id']


def closed_config(dist, *, migrate=False):
    config = json.loads((ROOT / 'worker/wrangler.jsonc').read_text(encoding='utf-8'))
    require(config == {'name': WORKER, 'compatibility_date': '2025-01-01',
                       'workers_dev': False, 'preview_urls': False,
                       'assets': {'directory': '../dist', 'not_found_handling': 'none'}},
            'UNEXPECTED_SYNTHETIC_CONFIG')
    config['assets']['directory'] = str(dist.resolve())
    if migrate:
        config['workers_dev'] = True
    return config


def main():
    global PHASE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reader', type=Path, required=True)
    parser.add_argument('--data', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--deploy', action='store_true')
    mode.add_argument('--migrate', action='store_true')
    args = parser.parse_args()
    event = os.environ.get('GITHUB_EVENT_NAME')
    approved_event = event == 'workflow_dispatch'
    if event == 'push':
        payload = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))
        approved_event = payload.get('before') == '307028f656567a93b1afc777253d9be5a34aa4a4'
    if args.migrate:
        approved_event = event == 'push' and payload.get('before') == MIGRATION_BASE
    require((args.deploy or args.migrate) and os.environ.get('GITHUB_REPOSITORY') == 'Grinch27/rss-generator'
            and os.environ.get('GITHUB_REF') == 'refs/heads/main'
            and approved_event,
            'SYNTHETIC_DEPLOYMENT_APPROVAL_REQUIRED')
    account = os.environ.get('CLOUDFLARE_ACCOUNT_ID', '')
    token = os.environ.get('CLOUDFLARE_API_TOKEN', '')
    require(re.fullmatch(r'[a-fA-F0-9]{32}', account) and bool(token), 'MISSING_DEPLOY_CREDENTIALS')
    PHASE = 'resolve_origin'
    origin = resolve_origin(account, token, migrate=args.migrate)
    with tempfile.TemporaryDirectory(prefix='rss-r6b-') as temp:
        work = Path(temp)
        PHASE = 'prepare'
        dist, snapshot = prepare(args.reader, args.data, work, origin, migrate=args.migrate)
        config = work / 'wrangler.json'
        config.write_text(json.dumps(closed_config(dist, migrate=args.migrate)), encoding='utf-8')
        receipt = work / 'receipt.ndjson'
        print(json.dumps({'prepared': True, 'source_snapshot_id': SOURCE_SNAPSHOT,
                          'distribution_snapshot_id': snapshot}), flush=True)
        env = dict(os.environ, WRANGLER_OUTPUT_FILE_PATH=str(receipt),
                   WRANGLER_LOG_SANITIZE='true', WRANGLER_SEND_METRICS='false')
        for name in ('RSS_DATA_TOKEN', 'WRITEONLY', 'GH_TOKEN', 'GITHUB_TOKEN'):
            env.pop(name, None)
        if args.migrate:
            PHASE = 'migration_target'
            check_migration_target(account, token)
        PHASE = 'deploy'
        print(json.dumps({'phase': PHASE, 'target': WORKER}), flush=True)
        result = subprocess.run(['npx', '--no-install', 'wrangler', 'deploy', '--config', str(config)],
                                cwd=ROOT / 'worker', env=env, check=False,
                                capture_output=True, text=True, timeout=480)
        PHASE = 'receipt'
        confirmed = parse_receipt(receipt.read_text(encoding='utf-8') if receipt.is_file() else '',
                                  result.returncode, WORKER, origin if args.migrate else None)
        print(json.dumps({'deployment_receipt': 'PASS', 'version_id': confirmed['version_id']}),
              flush=True)
        PHASE = 'endpoint_settings'
        settings = api_get(account, token, f'workers/scripts/{WORKER}/subdomain')['result']
        require(settings.get('enabled') is args.migrate and settings.get('previews_enabled') is False,
                'WORKERS_SUBDOMAIN_SETTINGS_MISMATCH')
        if args.migrate:
            version = confirmed['version_id']
            require(version != MIGRATION_VERSION_ID, 'MIGRATION_VERSION_UNCHANGED')
            deployment = check_migration_target(account, token, version=version, deployment=None)
            require(deployment != MIGRATION_DEPLOYMENT_ID, 'MIGRATION_DEPLOYMENT_UNCHANGED')
            print(json.dumps({'r6d3': 'PASS', 'deployment_confirmed': True,
                              'deployment_id': deployment, 'version_id': version,
                              'workers_dev': True, 'preview_urls': False,
                              'http_access': 'NOT_TESTED', 'access_policy': 'CONNECTOR_READBACK_REQUIRED'}),
                  flush=True)
        else:
            print(json.dumps({'r6b': 'PASS', 'deployment_confirmed': True,
                              'workers_dev': False, 'preview_urls': False,
                              'http_access': 'NOT_TESTED', 'access_policy': 'NOT_VERIFIED'}), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # No exception message or subprocess output: these may contain credentials or account data.
        print(json.dumps({'r6b': 'FAILED', 'phase': PHASE,
                          'error_type': type(exc).__name__,
                          'http_status': getattr(exc, 'code', None),
                          'deployment_may_have_occurred': PHASE in ('deploy', 'receipt', 'endpoint_settings')}),
              flush=True)
        raise SystemExit(1) from None
