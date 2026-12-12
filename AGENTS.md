# Repository instructions

- Public Generator owns generation, allowlisted staging and publication. Private rss-data is the sole authoritative data repository; public rss-reader is a pure client. Do not alter the old system.
- Preserve raw RSS/Atom, deterministic feed IDs, valid prior content and refresh/publish recovery. No Projection, Metadata, Body Chunk, dynamic registration or additional database.
- Only stage Generator-owned Data paths; never overwrite subscriptions or personal state. No force push; ambiguous deployment must not advance the success record.
- Assets-only `rss-gateway`; no legacy URL mapping in the new system. Production remains hard-disabled, and the local candidate refuses real execution until a separately authorized protected synthetic deployment verifies Access. Never treat noindex or hashed paths as authentication.
- Public logs contain only non-sensitive status. No real subscriptions, XML, detailed errors, credentials or private artifacts/caches. Keep dependency installation before private checkout; scope Git authentication to fetch/push.
- Preserve the approved Wrangler lock and exact Reader vendor pair. Synthetic acceptance never uses private data or deploys. Exit 77 is blocked, not success.
- ChatGPT Chat is the sole research and implementation agent. Use Public Generator Actions for native acceptance; no Private Data Actions. Manually provisioned WRITEONLY is mapped to RSS_DATA_TOKEN only in approved production steps; never use it in synthetic acceptance.
