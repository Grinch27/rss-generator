# R7-B2 offline one-time candidate; authorized synthetic inputs only at this stage.
# Unknown: real legacy catalog/XML compatibility and content publication approval.
# Follow-up: private-to-private import authorization; wire subscription/index guard into production.
# Risks: raw feed content may contain private data; approval is per feed, not content sanitization.
# Validation: stable IDs, XML semantics, fresh output, selected subscriptions only, no network/Git.
"""Convert approved legacy RSS baselines into a fresh Data directory, without publishing."""
import argparse
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from generate import (descriptor, feed_id, normalize_feed, now, read_json,
                      route_output, snapshot_id, write_json)


def enabled_ids(config):
    """Use the same route identity and flags as generate.refresh."""
    if config.get('schema_version') != 1 or not isinstance(config.get('subscriptions'), list):
        raise ValueError('INVALID_SUBSCRIPTIONS')
    seen = set()
    active = set()
    for record in config['subscriptions']:
        route = record['route']
        route_output(route)
        identifier = feed_id(route)
        enabled = record.get('enabled', True)
        if (identifier in seen or not isinstance(enabled, bool)
                or not isinstance(record.get('allow_empty', True), bool)):
            raise ValueError('INVALID_SUBSCRIPTION')
        seen.add(identifier)
        if enabled:
            active.add(identifier)
    return active


def check_enabled_index(config, index):
    """Candidate publication-scope guard; not yet connected to ci.py."""
    if index.get('schema_version') != 1 or not isinstance(index.get('feeds'), list):
        raise ValueError('INVALID_INDEX')
    indexed = [record['id'] for record in index['feeds']]
    if len(indexed) != len(set(indexed)) or set(indexed) != enabled_ids(config):
        raise ValueError('SUBSCRIPTION_INDEX_MISMATCH')


def source_file(root, relative, *, optional=False):
    path = root / relative
    if any(p.is_symlink() for p in (path, *path.parents) if p != root and p.is_relative_to(root)):
        raise ValueError('SYMLINK_SOURCE')
    if optional and not path.exists():
        return None
    if not path.is_file():
        raise ValueError('MISSING_SOURCE_FILE')
    return path


def migrate(source, output, approved_ids):
    """Prepare only explicitly selected, enabled legacy feeds with saved XML."""
    source = source.resolve(strict=True)
    output = output.absolute()
    if (output.exists() or output.is_symlink() or output.resolve() == source
            or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve())):
        raise ValueError('OUTPUT_MUST_BE_NEW_AND_SEPARATE')
    ids = list(approved_ids)
    if (not ids or len(ids) != len(set(ids))
            or any(not re.fullmatch('[a-f0-9]{64}', x) for x in ids)):
        raise ValueError('INVALID_APPROVED_IDS')
    old_index = read_json(source_file(source, 'site/_snapshot.json'), None)
    if (old_index.get('schema_version') != 2 or not old_index.get('snapshot_id')
            or not isinstance(old_index.get('feeds'), list)):
        raise ValueError('INVALID_LEGACY_SNAPSHOT')
    catalog = {record['id']: record for record in old_index['feeds']}
    if len(catalog) != len(old_index['feeds']):
        raise ValueError('DUPLICATE_LEGACY_DESCRIPTOR')
    subscriptions, entries, bodies, states = [], [], {}, {}
    for identifier in sorted(ids):
        registry = f'subscriptions/{identifier[:2]}/{identifier}.json'
        record = read_json(source_file(source, registry), None)
        route = record['route']
        fmt = route_output(route)
        allow_empty = record.get('allow_empty', True)
        if (record.get('schema_version') != 2 or record.get('output') != fmt
                or feed_id(route) != identifier or record.get('enabled') is not True
                or not isinstance(allow_empty, bool)):
            raise ValueError('INVALID_LEGACY_REGISTRATION')
        if (identifier not in catalog or catalog[identifier].get('output') != fmt
                or catalog[identifier].get('available') is not True):
            raise ValueError('APPROVED_BASELINE_UNAVAILABLE')
        relative = f'feeds/{fmt}/{identifier}.xml'
        xml = source_file(source, 'site/' + relative)
        # Match the neutral self-link already accepted by the sealed publisher.
        body = normalize_feed(xml.read_bytes(), fmt, allow_empty,
                              'https://example.invalid/reader/' + relative)
        bodies[relative] = body
        entries.append(descriptor(body, fmt, identifier, relative))
        subscriptions.append({'route': route, 'enabled': True, 'allow_empty': allow_empty})
        status_file = source_file(source, f'state/feeds/{identifier}.json', optional=True)
        last_success = None
        if status_file is not None:
            previous = read_json(status_file, {})
            if previous.get('id') != identifier:
                raise ValueError('LEGACY_STATE_ID_MISMATCH')
            last_success = previous.get('last_success_at')
            if last_success is not None and not isinstance(last_success, str):
                raise ValueError('INVALID_LEGACY_SUCCESS_TIME')
        states[identifier] = {'status': 'PRESERVED', 'last_success_at': last_success}
    config = {'schema_version': 1, 'subscriptions': subscriptions}
    identity = snapshot_id(entries, bodies)
    index = {'schema_version': 1, 'snapshot_id': identity, 'updated_at': now(), 'feeds': entries}
    check_enabled_index(config, index)
    # All input validation precedes creating the new directory. Never overwrite a target.
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    for relative, body in bodies.items():
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    write_json(output / 'subscriptions.json', config)
    write_json(output / 'index.json', index)
    # No refresh was attempted by the migration. Retain known prior success times only.
    write_json(output / 'state/refresh.json', {'attempted_at': None, 'feeds': states})
    return {'feeds': len(entries), 'snapshot_id': identity}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--feed-id', action='append', required=True,
                        help='Explicitly approved enabled legacy Feed ID; repeat as needed')
    args = parser.parse_args()
    try:
        result = migrate(args.source, args.output, args.feed_id)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError):
        # No real routes, URLs, XML or private file paths in output.
        parser.exit(1, 'Migration failed; inspect inputs in the authorized local environment.\n')
    print(f"Prepared {result['feeds']} feeds; no deployment performed.")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
