# R6-A: one approved experiment in rss-data/r6a-acceptance only.
# Unknown: PAT permissions and remote branch rules. Stop on any ambiguity.
# Risks: private history disclosure, unintended refs and credentials in public logs.
"""Use the existing generator and persistence function against a new synthetic history."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile

from ci import git_persist, REFRESH_PATHS
from fixtures import RSS, ATOM, RSS_ROUTE, ATOM_ROUTE
from generate import refresh, parse_feed, write_json

REMOTE = 'https://github.com/Grinch27/rss-data.git'
BRANCH = 'r6a-acceptance'
REF = 'refs/heads/' + BRANCH
PATHS = ('feeds', 'index.json', 'state/refresh.json')
PHASE = 'initialize'


def require(condition):
    if not condition:
        raise ValueError('Acceptance condition failed')


def git(directory, *args, auth=False, check=True):
    env = dict(os.environ)
    token = env.pop('RSS_DATA_TOKEN', None)
    env.pop('CLOUDFLARE_API_TOKEN', None)
    env.pop('CLOUDFLARE_ACCOUNT_ID', None)
    env.update(GIT_TERMINAL_PROMPT='0', GIT_AUTHOR_NAME='rss-generator',
               GIT_AUTHOR_EMAIL='rss-generator@users.noreply.github.com',
               GIT_COMMITTER_NAME='rss-generator',
               GIT_COMMITTER_EMAIL='rss-generator@users.noreply.github.com')
    if auth:
        require(bool(token))
        value = base64.b64encode(('x-access-token:' + token).encode()).decode()
        env.update(GIT_CONFIG_COUNT='1',
                   GIT_CONFIG_KEY_0='http.https://github.com/.extraheader',
                   GIT_CONFIG_VALUE_0='AUTHORIZATION: basic ' + value)
    return subprocess.run(['git', '-C', str(directory), *args], env=env,
                          capture_output=True, text=True, check=check, timeout=60)


def main():
    global PHASE
    require(os.environ.get('GITHUB_REPOSITORY') == 'Grinch27/rss-generator')
    require(os.environ.get('GITHUB_REF') == 'refs/heads/main')
    require(bool(os.environ.get('RSS_DATA_TOKEN')))
    require(set(PATHS) == REFRESH_PATHS)
    with tempfile.TemporaryDirectory(prefix='rss-r6a-') as tmp:
        data = Path(tmp) / 'data'
        data.mkdir()
        PHASE = 'read_remote_refs'
        # Only the main ref identity is read; no main commit or tree is fetched.
        main_before = git(data, 'ls-remote', '--exit-code', REMOTE,
                          'refs/heads/main', auth=True).stdout.strip()
        existing = git(data, 'ls-remote', '--exit-code', REMOTE, REF,
                       auth=True, check=False)
        require(existing.returncode == 2 and not existing.stdout.strip())
        print('private_auth_read=PASS; synthetic_branch_absent=PASS', flush=True)

        PHASE = 'create_synthetic_branch'
        git(data, 'init', '-b', BRANCH)
        git(data, 'remote', 'add', '-t', BRANCH, 'origin', REMOTE)
        git(data, 'commit', '--allow-empty', '-m', 'data: initialize synthetic acceptance')
        root = git(data, 'rev-parse', 'HEAD').stdout.strip()
        git(data, 'push', 'origin', 'HEAD:' + REF, auth=True)
        print('independent_synthetic_branch=PASS', flush=True)

        PHASE = 'generate'
        write_json(data / 'subscriptions.json', {
            'schema_version': 1,
            'subscriptions': [{'route': RSS_ROUTE}, {'route': ATOM_ROUTE}],
        })
        sources = {RSS_ROUTE: RSS, ATOM_ROUTE: ATOM}
        result = refresh(data, sources.__getitem__)
        require(result['publishable'] and result['changed'])
        index = json.loads((data / 'index.json').read_text(encoding='utf-8'))
        require(len(index['feeds']) == 2)
        expected = {'index.json', 'state/refresh.json'}
        for feed in index['feeds']:
            path = feed['path']
            require(isinstance(path, str))
            parse_feed((data / path).read_bytes(), Path(path).parent.name)
            expected.add(path)
        require(len(expected) == 4)
        print('synthetic_rss_atom_generation=PASS', flush=True)

        PHASE = 'git_persist'
        require(git_persist(data, PATHS, ('subscriptions.json',), branch=BRANCH))
        commit = git(data, 'rev-parse', 'HEAD').stdout.strip()
        require(commit != root)
        tracked = set(git(data, 'ls-tree', '-r', '--name-only', 'HEAD').stdout.splitlines())
        require(tracked == expected)
        print('git_persist_write=PASS; allowlisted_files=4', flush=True)

        PHASE = 'unchanged_persist'
        require(not git_persist(data, PATHS, ('subscriptions.json',), branch=BRANCH))
        require(git(data, 'rev-parse', 'HEAD').stdout.strip() == commit)
        print('unchanged_persist=PASS', flush=True)

        PHASE = 'remote_readback'
        check = Path(tmp) / 'check'
        check.mkdir()
        git(check, 'clone', '--branch', BRANCH, '--single-branch',
            '--no-tags', REMOTE, '.', auth=True)
        require(git(check, 'rev-parse', 'HEAD').stdout.strip() == commit)
        require(git(check, 'rev-list', '--max-parents=0', 'HEAD').stdout.strip() == root)
        require(set(git(check, 'ls-tree', '-r', '--name-only', 'HEAD').stdout.splitlines()) == expected)
        for path in expected:
            require((check / path).read_bytes() == (data / path).read_bytes())
        print('remote_readback=PASS; independent_root=PASS', flush=True)

        PHASE = 'main_ref_unchanged'
        main_after = git(data, 'ls-remote', '--exit-code', REMOTE,
                         'refs/heads/main', auth=True).stdout.strip()
        require(main_before == main_after)
        print(json.dumps({'r6a': 'PASS', 'files': len(expected),
                          'main_ref_unchanged': True,
                          'duplicate_commit': False, 'deployment': False}), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Never print subprocess output, URLs, tokens, raw exceptions or private refs.
        print(json.dumps({'r6a': 'FAILED', 'phase': PHASE,
                          'error_type': type(exc).__name__,
                          'exit_code': getattr(exc, 'returncode', None)}), flush=True)
        raise SystemExit(1) from None
