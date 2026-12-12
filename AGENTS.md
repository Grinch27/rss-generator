# Repository instructions

- Private Generator owns generation, allowlisted staging, and the sole production publication entry. Reader and Data remain separate repositories; no old system mutation.
- Preserve raw RSS/Atom, deterministic legacy Feed ID, valid-baseline retention and refresh/publish modes. No Projection, Metadata pages, Body Chunks, dynamic registration or additional infrastructure.
- Explicitly stage only Generator-owned Data paths; never overwrite subscriptions or personal state. No forced push; ambiguous publication must not advance the success record.
- Worker name `rss-gateway`; only independent approved origin. Keep production workflow hard-disabled and scheduling inactive until explicit authorization. No secrets, deployment or real data during synthetic acceptance.
- Pin Wrangler and preserve exact Reader vendor files. Prefer minimum meaningful validation; do not rerun unchanged historical experiments without need. Never treat mocks as native acceptance.
