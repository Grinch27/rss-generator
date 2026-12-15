# R6-D2 local candidate: fixed public UUID path; not authentication; never deploy.
# Unknown: live Cloudflare route behavior, vendor/runtime acceptance, public-data approval.
# Risks: accidental private file exposure; explicit allowlist and validated paths.
import argparse
import json
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit

from generate import ATOM, parse_feed, snapshot_id, write_json

READER_PATH = 'rss-reader/6b11223d-f1e4-83e9-9a99-4c3b6cb55c95'
APP_FILES=('index.html','reader.css','reader.js','reader-data.js','reader-store.js')
VENDOR_FILES=('vendor/purify.min.js','vendor/DOMPurify-LICENSE.txt')


def regular(path):
    if path.is_symlink() or not path.is_file(): raise ValueError('INVALID_FILE')
    return path


def distribution_feed(body, path, origin):
    """Replace exactly the original normalized self-link; preserve other bytes."""
    output = Path(path).parent.name
    root = parse_feed(body, output)
    parent = root if output == 'atom' else root.find('channel')
    links = [n.get('href') for n in parent.findall(ATOM+'link') if n.get('rel') == 'self']
    allowed = ('https://example.invalid/reader/'+path, origin+'/reader/'+path)
    if len(links) != 1 or links[0] not in allowed:
        raise ValueError('UNEXPECTED_SOURCE_SELF_LINK')
    before = f'href="{links[0]}"'.encode()
    if body.count(before) != 1:
        raise ValueError('AMBIGUOUS_SELF_LINK')
    after = f'href="{origin}/{READER_PATH}/{path}"'.encode()
    result = body.replace(before, after, 1)
    parse_feed(result, output)
    return result


def stage(reader,data,dist,*,require_vendor=False,public_origin=None):
    # The legacy local fixture path is retained only when no public origin is supplied.
    reader_path = 'reader'
    if public_origin is not None:
        u = urlsplit(public_origin)
        if (u.scheme != 'https' or not u.hostname or u.username is not None
                or u.password is not None or u.path not in ('', '/') or u.query or u.fragment
                or not u.hostname.startswith('rss-gateway.') or not u.hostname.endswith('.workers.dev')
                or u.netloc != u.hostname):
            raise ValueError('INVALID_DISTRIBUTION_ORIGIN')
        public_origin = public_origin.rstrip('/')
        reader_path = READER_PATH
    if dist.exists(): raise ValueError('OUTPUT_MUST_BE_NEW')
    for origin in (reader,data):
        if origin.resolve() in dist.resolve().parents or dist.resolve() in origin.resolve().parents:
            raise ValueError('OVERLAPPING_OUTPUT')
    index=json.loads(regular(data/'index.json').read_text())
    if index.get('schema_version')!=1 or not isinstance(index.get('feeds'),list): raise ValueError('INVALID_INDEX')
    allow_top={'schema_version','snapshot_id','updated_at','feeds'}
    if set(index)-allow_top: raise ValueError('PRIVATE_INDEX_FIELDS')
    files=[];seen=set()
    for f in index['feeds']:
        if set(f)!={'id','title','site_url','path'} or not re.fullmatch('[a-f0-9]{64}',f['id']) or f['id'] in seen: raise ValueError('INVALID_DESCRIPTOR')
        seen.add(f['id']);path=f['path']
        if path is None: continue
        if path not in (f"feeds/rss/{f['id']}.xml",f"feeds/atom/{f['id']}.xml"):raise ValueError('INVALID_PATH')
        src=regular(data/path)
        if not src.resolve().is_relative_to(data.resolve()):raise ValueError('INVALID_PATH')
        parse_feed(src.read_bytes(),Path(path).parent.name);files.append((src,path))
    vendor_present = [(reader/name).exists() for name in VENDOR_FILES]
    if any(vendor_present) and not all(vendor_present):
        raise ValueError('INCOMPLETE_DOMPURIFY_VENDOR')
    if require_vendor and not all(vendor_present):
        raise ValueError('DOMPURIFY_REQUIRED')
    app_files = APP_FILES + (VENDOR_FILES if all(vendor_present) else ())
    for name in app_files:
        src = regular(reader/name)
        if not src.resolve().is_relative_to(reader.resolve()):
            raise ValueError('INVALID_APP_PATH')
    bodies = None
    if public_origin is not None:
        source_bodies = {path: src.read_bytes() for src,path in files}
        if snapshot_id(index['feeds'], source_bodies) != index.get('snapshot_id'):
            raise ValueError('SOURCE_SNAPSHOT_MISMATCH')
        bodies = {path: distribution_feed(body, path, public_origin)
                  for path,body in source_bodies.items()}
        index['snapshot_id'] = snapshot_id(index['feeds'], bodies)
    out=dist/reader_path;out.mkdir(parents=True)
    for name in app_files:
        target = out/name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(reader/name,target)
    # Missing vendor is permitted only for local text-only experiments.
    if bodies is None:
        shutil.copyfile(data/'index.json',out/'index.json')
    else:
        write_json(out/'index.json', index)
    for src,path in files:
        target=out/path;target.parent.mkdir(parents=True,exist_ok=True)
        if bodies is None:
            shutil.copyfile(src,target)
        else:
            target.write_bytes(bodies[path])
    (dist/'_headers').write_text(f'/*\n  X-Robots-Tag: noindex, nofollow\n  X-Content-Type-Options: nosniff\n  Cache-Control: private, no-store\n  Referrer-Policy: no-referrer\n/{reader_path}/feeds/rss/*\n  Content-Type: application/rss+xml; charset=utf-8\n/{reader_path}/feeds/atom/*\n  Content-Type: application/atom+xml; charset=utf-8\n')
    return index['snapshot_id']


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Local staging, no deployment')
    for name in ('reader','data','dist'):parser.add_argument(name,type=Path)
    parser.add_argument('--require-vendor',action='store_true')
    args=parser.parse_args();print(stage(args.reader,args.data,args.dist,require_vendor=args.require_vendor))
