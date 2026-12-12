# R3 local staging only; never deploy. No private data or credential reads.
# Unknown: platform upload/version behavior, production config/authorization.
# Risks: accidental private file exposure; explicit allowlist and validated paths.
import argparse
import json
from pathlib import Path
import re
import shutil
from generate import parse_feed

APP_FILES=('index.html','reader.css','reader.js','reader-data.js','reader-store.js')
VENDOR_FILES=('vendor/purify.min.js','vendor/DOMPurify-LICENSE.txt')


def regular(path):
    if path.is_symlink() or not path.is_file(): raise ValueError('INVALID_FILE')
    return path


def stage(reader,data,dist,*,require_vendor=False):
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
    out=dist/'reader';out.mkdir(parents=True)
    for name in app_files:
        target = out/name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(reader/name,target)
    # Missing vendor is permitted only for local text-only experiments.
    shutil.copyfile(data/'index.json',out/'index.json')
    for src,path in files:
        target=out/path;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,target)
    (dist/'_headers').write_text('/*\n  X-Robots-Tag: noindex, nofollow\n  X-Content-Type-Options: nosniff\n  Cache-Control: public, max-age=0, must-revalidate\n/reader/feeds/rss/*\n  Content-Type: application/rss+xml; charset=utf-8\n/reader/feeds/atom/*\n  Content-Type: application/atom+xml; charset=utf-8\n')
    return index['snapshot_id']


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Local staging, no deployment')
    for name in ('reader','data','dist'):parser.add_argument(name,type=Path)
    parser.add_argument('--require-vendor',action='store_true')
    args=parser.parse_args();print(stage(args.reader,args.data,args.dist,require_vendor=args.require_vendor))
