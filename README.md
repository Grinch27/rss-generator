# rss-generator

Scheduled RSS generation and distribution using RSSHub, GitHub Actions and Cloudflare Workers.

R5.3 candidate: Public Generator, Public Reader, Private Data. `generate.py` owns RSS/Atom refresh; `publish.py` stages only allowlisted assets; `ci.py` combines coordination, Git persistence and the future Wrangler adapter. Static Assets-only; the legacy `/ghactions-rss/*` route is removed in the new system. The old system is unaffected. Reader and XML remain at `/reader/` and `/reader/feeds/{rss,atom}/<feed_id>.xml`.

## Not production-ready

`rss.yml` is hard-disabled; schedule remains commented. The `ci.py` CLI also refuses real execution until independent Access and deployment approval. Do not configure credentials or deploy real data. `workers_dev: false` and `preview_urls: false` close default public entry points in this candidate. The future approved endpoint is workers.dev behind Access; do not flip these flags before separate authorization. `Cache-Control: private, no-store` is not authentication. Before enabling production, deploy synthetic assets only, configure Cloudflare Access for all production entry points, separately approve enabling workers.dev for that synthetic version, verify unauthorized and authorized requests and alternate endpoints, and separately authorize real data. Enable the production adapter only after that review. Keep preview URLs disabled. The provider receipt and credential flows remain unverified.

Wrangler 4.173.1 and its exact Dependabot lock (ws 8.23.1) are approved for synthetic acceptance; native compatibility is pending. Node.js 24 is selected for acceptance. Do not merge Dependabot automatically. Reader DOMPurify 3.4.17 and license remain fixed in the public Reader repository.

## Local acceptance

Use the pinned public Reader revision and exact existing lockfile. `acceptance.yml` uses synthetic data, no private Data or deployment; its push job is restricted to the first update from the approved R4 baseline, with manual invocation also supported. Production remains disabled. The future production workflow maps the manually configured WRITEONLY secret to RSS_DATA_TOKEN.

```bash
npm --prefix worker ci
python -m pip install playwright==1.57.0
python -m playwright install --with-deps chromium
python tests/native_browser.py --reader /path/to/rss-reader
CLOUDFLARE_CF_FETCH_ENABLED=false node tests/workerd-test.mjs
```

The original failed R4 run 48910045583 is retained as a billing-blocked baseline. Re-running it tests R4, not R5. Local source validation is not native runtime or Cloudflare Access acceptance.
