# R3.1 native browser acceptance entry: synthetic files only, loopback server.
# Unknown: browser policy, exact DOMPurify availability; never bypass restrictions.
# No GitHub credentials, production data, external fetches or deployments.
import argparse
from functools import partial
import json
from pathlib import Path
import shutil
import sys
import tempfile
from playwright.sync_api import sync_playwright, Error
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fixtures import RSS, ATOM, RSS_ROUTE, ATOM_ROUTE, Quiet, server
from generate import refresh
from publish import stage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chromium',default=shutil.which('chromium'))
    parser.add_argument('--reader', type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='rss-native-') as td, sync_playwright() as p:
        data = Path(td)/'data'; data.mkdir()
        (data/'subscriptions.json').write_text(json.dumps({'schema_version': 1, 'subscriptions': [{'route': RSS_ROUTE}, {'route': ATOM_ROUTE}]}), encoding='utf-8')
        refresh(data,{RSS_ROUTE:RSS,ATOM_ROUTE:ATOM}.__getitem__)
        dist = Path(td)/'dist'; stage(args.reader.resolve(),data,dist,require_vendor=True)
        options = {'executable_path':args.chromium} if args.chromium else {}
        browser = p.chromium.launch(**options)
        try:
            with server(partial(Quiet,directory=str(dist))) as origin:
                context = browser.new_context()
                # Only allow the local origin and built-in data/blob URLs.
                context.route('**/*',lambda route: route.continue_() if route.request.url.startswith(origin+'/') or route.request.url.startswith(('data:','blob:')) else route.abort())
                page = context.new_page()
                try:
                    page.goto(origin+'/reader/',wait_until='domcontentloaded',timeout=10000)
                except Error as error:
                    if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(error):
                        print(json.dumps({'native_browser':'BLOCKED','reason':'ERR_BLOCKED_BY_ADMINISTRATOR'}));return 77
                    raise
                page.wait_for_function("document.querySelector('#status').textContent.startsWith('live:')")
                try:
                    stored = page.evaluate('''async()=>{const {cached}=await import('./reader-store.js');await cached('r31-test','persisted');return cached('r31-test');}''')
                except Error as error:
                    if any(x in str(error) for x in ('SecurityError','access is denied','access denied','not allowed')):
                        print(json.dumps({'native_browser':'BLOCKED','reason':'IndexedDB denied'}));return 77
                    raise
                assert stored=='persisted'
                page.get_by_role('button',name='New duplicate',exact=True).click()
                page.locator('#star').click()
                page.wait_for_function('''async()=>{const {cached}=await import('./reader-store.js');return Object.values((await cached('personal'))?.state?.articles||{}).some(r=>r.marked?.value&&r.snapshot?.value?.content.includes('全文'));}''')
                page.reload();page.wait_for_function("document.querySelector('#status').textContent.startsWith('live:')")
                page.locator('#favorites').click();assert page.locator('#list li').count()==1
                assert page.evaluate("async()=>{const {cached}=await import('./reader-store.js');return await cached('r31-test')==='persisted';}")
                # Network failure without navigating to a new page.
                context.set_offline(True);page.locator('#refresh').click();page.wait_for_function("document.querySelector('#status').textContent.startsWith('cache:')")
                context.set_offline(False)
                vendor = page.evaluate('globalThis.DOMPurify?.version || null')
                if vendor is None:
                    print(json.dumps({'native_browser':'PARTIAL','indexeddb':'PASS','reload_favorite':'PASS','offline_feed':'PASS','html':'BLOCKED_MISSING_VENDOR'}));return 77
                assert vendor=='3.4.17'
                result = page.evaluate('''async()=>{const {articleFragment}=await import('./reader-data.js');const root=document.createElement('div');root.append(articleFragment({content:'<p>正文 <b>粗体</b></p><script>throw Error("unsafe")</script><form><input></form>',url:'https://example.invalid/'}));return {bold:root.querySelector('b')?.textContent,script:!!root.querySelector('script'),form:!!root.querySelector('form')};}''')
                assert result=={'bold':'粗体','script':False,'form':False}
                print(json.dumps({'native_browser':'PASS','indexeddb':'PASS','reload_favorite':'PASS','offline_feed':'PASS','dompurify':vendor,'html':'PASS'}))
                return 0
        finally:
            browser.close()


if __name__=='__main__':
    raise SystemExit(main())
