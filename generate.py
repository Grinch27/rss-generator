# R3 synthetic/local prototype. No Git writes, no production network or credentials.
# Unknown: live RSSHub XML variants and route normalization; retain legacy IDs.
# Follow-up: production integration, permission review, publication retry record.
# Risks: malformed XML, incomplete baselines, unintended exposure; validate before writes.
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlsplit, unquote
from urllib.request import urlopen, Request, build_opener, HTTPRedirectHandler
import xml.etree.ElementTree as ET

ATOM = '{http://www.w3.org/2005/Atom}'
MAX_BYTES = 25_000_000


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def feed_id(route):
    return hashlib.sha256(('v1\n' + route).encode()).hexdigest()


def route_output(route):
    if not isinstance(route, str) or not route.startswith('/') or route.startswith('//') or len(route) > 4096 or re.search(r'[\\\x00-\x20\x7f#]', route):
        raise ValueError('INVALID_ROUTE')
    parsed = urlsplit(route)
    for segment in parsed.path.split('/'):
        decoded = unquote(segment, errors='strict')
        if decoded in ('.', '..') or re.search(r'[\x00-\x1f\x7f]', decoded):
            raise ValueError('INVALID_ROUTE')
    formats = [v for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k == 'format']
    if len(formats) > 1 or (formats and formats[0] not in ('rss','atom')):
        raise ValueError('INVALID_FORMAT')
    return formats[0] if formats else 'rss'


def parse_feed(body, output, allow_empty=True):
    if len(body) > MAX_BYTES:
        raise ValueError('FEED_TOO_LARGE')
    decoded = body.decode('utf-8-sig')  # Candidate only accepts UTF-8; no alternate encoding yet.
    if re.search(r'<!\s*(DOCTYPE|ENTITY)', decoded, re.I):
        raise ValueError('XML_DECLARATION_REJECTED')
    root = ET.fromstring(body)
    if output == 'atom':
        if root.tag != ATOM+'feed':
            raise ValueError('INVALID_ATOM')
        count = len(root.findall(ATOM+'entry'))
    else:
        if root.tag != 'rss' or root.find('channel') is None:
            raise ValueError('INVALID_RSS')
        count = len(root.find('channel').findall('item'))
    if not count and not allow_empty:
        raise ValueError('EMPTY_FEED_REJECTED')
    return root


def normalize_feed(body, output, allow_empty, self_url):
    root = parse_feed(body, output, allow_empty)
    parent = root if output == 'atom' else root.find('channel')
    for node in list(parent.findall(ATOM+'link')):
        if node.get('rel') == 'self':
            parent.remove(node)
    # Synthetic public self URL contains no private original route/query parameters.
    ET.SubElement(parent, ATOM+'link', {'rel':'self','href':self_url,'type':f'application/{output}+xml'})
    result = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    if len(result) > MAX_BYTES:
        raise ValueError('NORMALIZED_FEED_TOO_LARGE')
    return result


def same_feed_content(previous, current, output):
    if previous == current:
        return True
    roots = [parse_feed(b, output) for b in (previous, current)]
    for root in roots:
        parent = root if output == 'atom' else root.find('channel')
        for node in parent.findall(ATOM+'updated' if output == 'atom' else 'lastBuildDate'):
            parent.remove(node)
    return ET.tostring(roots[0]) == ET.tostring(roots[1])


def descriptor(body, output, identifier, path):
    root = parse_feed(body, output)
    parent = root if output == 'atom' else root.find('channel')
    title = (parent.findtext(ATOM+'title' if output == 'atom' else 'title') or '').strip() or 'Untitled feed'
    if output == 'atom':
        link = next((e for e in parent.findall(ATOM+'link') if e.get('rel','alternate') == 'alternate'), None)
        site = link.get('href','') if link is not None else ''
    else:
        site = (parent.findtext('link') or '').strip()
    try:
        u = urlsplit(site)
        if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None:
            site = ''
    except ValueError:
        site = ''
    return {'id':identifier,'title':title,'site_url':site,'path':path}


def read_json(path, default):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def snapshot_id(entries, bodies):
    """Identity of feed descriptors and exact feed bytes, independent of clocks."""
    digest=hashlib.sha256(json.dumps(entries,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())
    for path,body in sorted(bodies.items()):
        digest.update(path.encode()+b'\0'+hashlib.sha256(body).digest())
    return digest.hexdigest()


def refresh(data, fetcher, *, public_origin="https://example.invalid"):
    origin = urlsplit(public_origin)
    if (origin.scheme != "https" or not origin.hostname or origin.username is not None
            or origin.password is not None or origin.path not in ("", "/") or origin.query or origin.fragment):
        raise ValueError("INVALID_PUBLIC_ORIGIN")
    public_origin = public_origin.rstrip("/")
    config = read_json(data/'subscriptions.json', {})
    if config.get('schema_version') != 1 or not isinstance(config.get('subscriptions'), list):
        raise ValueError('INVALID_SUBSCRIPTIONS')
    old = read_json(data/'index.json', {'feeds':[]})
    old_entries = {f['id']:f for f in old['feeds']}
    last = read_json(data/'state/refresh.json', {'feeds':{}})['feeds']
    results, entries, bodies, seen = {}, [], {}, set()
    active = []
    for sub in config['subscriptions']:
        if not isinstance(sub.get('enabled',True), bool) or not isinstance(sub.get('allow_empty',True), bool):
            raise ValueError('INVALID_SUBSCRIPTION_FLAGS')
        route = sub['route']; out = route_output(route); identifier=feed_id(route)
        if identifier in seen: raise ValueError('DUPLICATE_SUBSCRIPTION')
        seen.add(identifier)
        if sub.get('enabled',True): active.append((sub,route,out,identifier))
    blocked = False
    for sub,route,out,identifier in sorted(active,key=lambda x:x[3]):
        path=f'feeds/{out}/{identifier}.xml'; file=data/path
        baseline=None
        if file.exists():
            try:
                baseline=file.read_bytes();parse_feed(baseline,out,sub.get('allow_empty',True))
            except (ValueError,ET.ParseError,UnicodeError): baseline=None
        try:
            body=normalize_feed(fetcher(route),out,sub.get('allow_empty',True),public_origin+'/reader/'+path)
            if baseline is not None and same_feed_content(baseline,body,out): body=baseline
            results[identifier]={'status':'UPDATED','last_success_at':now()}
        except (ValueError,ET.ParseError,UnicodeError,OSError) as e:
            body=baseline
            status='PRESERVED' if body is not None else 'BLOCKED' if old_entries.get(identifier,{}).get('path') else 'UNAVAILABLE'
            results[identifier]={'status':status,'last_success_at':last.get(identifier,{}).get('last_success_at'),'error':type(e).__name__}
            blocked |= status=='BLOCKED'
        if body is None:
            entries.append({'id':identifier,'title':'Pending feed','site_url':'','path':None})
        else:
            bodies[path]=body;entries.append(descriptor(body,out,identifier,path))
    write_json(data/'state/refresh.json',{'attempted_at':now(),'feeds':results})
    if blocked or (active and not bodies):
        return {'publishable':False,'changed':False,'results':results}
    identity=snapshot_id(entries,bodies)
    changed=identity!=old.get('snapshot_id')
    if changed:
        for path,body in bodies.items():
            target=data/path;target.parent.mkdir(parents=True,exist_ok=True)
            if not target.exists() or target.read_bytes()!=body: target.write_bytes(body)
        write_json(data/'index.json',{'schema_version':1,'snapshot_id':identity,'updated_at':now(),'feeds':entries})
    return {'publishable':True,'changed':changed,'results':results}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def local_fetch(base, route):
    if urlsplit(base).hostname not in ('127.0.0.1','localhost','::1'):
        raise ValueError('LOCAL_ONLY')
    with build_opener(NoRedirect()).open(Request(base.rstrip('/')+route), timeout=10) as response:
        if response.status != 200 or response.headers.get_content_type() not in ('application/rss+xml','application/atom+xml','application/xml','text/xml'):
            raise ValueError('INVALID_RESPONSE')
        return response.read(MAX_BYTES+1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='R3 local synthetic refresh; no Git operations')
    parser.add_argument('data',type=Path);parser.add_argument('--local-rsshub',required=True)
    args=parser.parse_args();result=refresh(args.data,lambda route:local_fetch(args.local_rsshub,route));print(json.dumps(result));raise SystemExit(0 if result['publishable'] else 1)
