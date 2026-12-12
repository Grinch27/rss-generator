# R4.1 synthetic native acceptance fixtures, extracted from R3.2; no private input.
# Unknown: actual browser policies and upstream feeds; never contact production.
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import threading
from xml.sax.saxutils import escape
from generate import feed_id

RSS_ROUTE='/example/topic'
ATOM_ROUTE='/example/news?format=atom'
RSS_ID=feed_id(RSS_ROUTE)
ATOM_ID=feed_id(ATOM_ROUTE)


def item(title,*,guid='',link='',date='',content=''):
    return '<item><title>'+escape(title)+'</title>'+ (f'<guid>{escape(guid)}</guid>' if guid else '')+(f'<link>{escape(link)}</link>' if link else '')+(f'<pubDate>{escape(date)}</pubDate>' if date else '')+f'<description>{escape(content)}</description></item>'


def rss(items,clock='Wed, 10 Dec 2025 00:00:00 GMT',site='https://Example.org:443/base/index.html'):
    return ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>RSS test</title><link>'+escape(site)+'</link><lastBuildDate>'+clock+'</lastBuildDate>'+''.join(items)+'</channel></rss>').encode()


RSS=rss([
    item('Old duplicate',guid='中文-id',content='<p>Old</p>'),
    item('New duplicate',guid='中文-id',content='<p>全文 &amp; body</p>'),
    item('Relative URL',link='../path?q=1&q=2#part'),
    item('Raw unicode URL',link='https://Example.org:443/中文?q=中文'),
    item('Unicode host',link='https://例子.测试/path'),
    item('Fallback local timestamp',date='2026-12-10T08:00:00'),
    item('RFC timestamp',date='Thu, 10 Dec 2026 08:00:00 +0800'),
    item('RFC no timezone',date='10 Dec 2026 08:00:00'),
    item('Fraction timestamp',date='2026-12-10T08:00:00.123456+08:00'),
    item('HTML &amp; title',date='2026-12-10'),
    item('Invalid date',date='2026-02-30T08:00:00'),
    item('Encoded dot',link='https://example.org/a/%2e%2e/b'),
])
ATOM=b'''<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom test</title><link href="https://example.org/news/"/><updated>2026-12-10T00:00:00Z</updated><entry><title>Atom id</title><id>urn:example:one</id><published>2026-12-10T01:00:00Z</published><content type="html">&lt;p&gt;Atom body&lt;/p&gt;</content></entry><entry><title>Atom relative</title><link href="child?x=1"/><updated>2026-12-10T03:00:00</updated><content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml"><p>Nested <b>body</b></p></div></content></entry><entry><title>Atom plain</title><updated>2026-12-10T06:00:00+02:00</updated><content type="text">A &amp; B</content></entry></feed>'''
NOBASE=rss([item('No base',link='relative',date='2026-12-10T00:00:00')],site='')


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*args): pass


@contextmanager
def server(handler):
    instance=ThreadingHTTPServer(('127.0.0.1',0),handler)
    t=threading.Thread(target=instance.serve_forever,daemon=True);t.start()
    try:yield f'http://127.0.0.1:{instance.server_port}'
    finally:instance.shutdown();instance.server_close();t.join()


