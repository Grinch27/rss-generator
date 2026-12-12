# rss-generator

Scheduled RSS generation and distribution using RSSHub, GitHub Actions and Cloudflare Workers.

`generate.py` refreshes RSS/Atom and retains valid prior content; `publish.py` assembles an allowlisted Static Assets directory; `coordinate.py` handles refresh/publish and last confirmed publication identity; `ci.py` is the future authorized Git/Wrangler adapter. The Worker maps `/ghactions-rss/*` to static XML and does not access GitHub. Target name: `rss-gateway`; public origin remains unset until separately approved.

## Initialization status

`rss.yml` is hard-disabled (`false && ...`); its schedule is commented out. Keep `RSS_VNEXT_ENABLED` unset/false. Do not run `ci.py --apply`, configure credentials, deploy, or migrate real data. Wrangler is pinned to 4.155.0; a compatible `worker/package-lock.json` is still required. Exact Reader DOMPurify files are also required. The old system remains untouched.

## Independent acceptance candidate

`acceptance.yml` is manual-only and hard-disabled until separately authorized. It checks out only this Generator and a selected public Reader commit, installs pinned Wrangler and Playwright, generates synthetic content in a temporary directory and exercises the native Chromium/IndexedDB/HTML and Workerd paths. It uses no Data checkout, production token, deployment, or Git writes. `tests/` contains the adapted native entry points. Actual execution remains pending.

After dependencies are restored, local commands from this repository:

```bash
npm --prefix worker ci
python tests/native_browser.py --reader /path/to/rss-reader
node tests/workerd-test.mjs
```

Install Playwright 1.57.0 and its Chromium separately in an authorized environment. Exit 77 means environment blocked, not success.
