# ponia-l3 — L3 report ingest

Cloudflare Worker at `https://l3.ponia.org` that receives anonymous run reports from PoniaMDM,
stores them in D1 and lets the PoniaIdent aggregator pull them once a day. It never aggregates.

Contract (owned by PoniaIdent, read-only here):

- `schema/l3-report-v1.json` — what a batch may contain; the Worker refuses anything else
- `docs/17` (design), `docs/18` (this service), `docs/19` (client side)

## Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/v1/health` | none | status, schema range, today's counts; no ids |
| `POST` | `/v1/reports` | `X-Ponia-Token-Hash`, `X-Invite` while invite-only | upload one batch (gzip JSON, ≤ 256 KB, ≤ 500 reports) |
| `DELETE` | `/v1/users/{user_id}` | `Bearer <user_token>` | withdraw a person: delete all their raw rows |
| `DELETE` | `/v1/installs/{install_id}` | `Bearer <user_token>` | withdraw one machine |
| `GET` | `/v1/export/index` | `Bearer <L3_EXPORT_TOKEN>` | days held in D1 with counts |
| `GET` | `/v1/export?day=YYYY-MM-DD` | `Bearer <L3_EXPORT_TOKEN>` | that UTC day as gzip JSON Lines in the shape of PoniaIdent `schema/l3-export-v1.json`, ids included |
| `GET` | `/v1/revoked` | `Bearer <L3_EXPORT_TOKEN>` | people and machines withdrawn in the last 400 days, so the aggregator can drop them from its archive |

### Additions to docs/18

- **Token registration.** Uploads carry `X-Ponia-Token-Hash: <sha256 hex of user_token>`. The first
  upload of a `user_id` records it; later values are ignored. Missing or malformed → `400 bad_value`
  with `field: "X-Ponia-Token-Hash"`. The token itself is only ever sent on `DELETE`.
- **No R2.** Raw rows stay in D1; the aggregator pulls each day through `/v1/export`. The daily
  cleanup drops rows older than 90 days, but never a day after `last_export_day`, so an unpulled day
  waits until it is pulled.
- **Withdrawn ids.** After `DELETE`, uploads from that person or machine get `403 user_revoked` /
  `403 install_revoked`.
- **Exempt list.** People in the `exempt` table skip quota, the IP limit and quarantine. Ids are
  kept out of git (`seed/*.local.sql`).
- **IP limit.** 60 uploads per minute per IP through Cloudflare's rate limiter; no counter is stored.
- **Rejected reports** in a `202` answer carry `field`, and `rejected_total` gives the full count
  when more than 20 were refused.

## First setup (once)

Needs a token with Workers Scripts:Edit and D1:Edit on the account.

```sh
cd l3
npm ci
npx wrangler d1 create ponia_l3                  # copy database_id into wrangler.toml
npx wrangler d1 migrations apply ponia_l3 --remote
npx wrangler secret put L3_EXPORT_TOKEN           # long random string, shared with the aggregator
npx wrangler secret put L3_INVITE_CODE            # invite-only stage; delete the secret to open up
npx wrangler d1 execute ponia_l3 --remote --file seed/exempt.local.sql
npx wrangler deploy                               # also binds l3.ponia.org (custom domain)
```

GitHub secrets for `.github/workflows/l3.yml`: `CLOUDFLARE_L3_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`.
After that every push touching `l3/` runs the tests, applies migrations and deploys.

## Operations

```sh
# pause / resume ingest (clients see 503 and retry later)
npx wrangler d1 execute ponia_l3 --remote --command "UPDATE settings SET value='1' WHERE key='ingest_paused'"
npx wrangler d1 execute ponia_l3 --remote --command "UPDATE settings SET value='0' WHERE key='ingest_paused'"

# add a tester to the exempt list
npx wrangler d1 execute ponia_l3 --remote --command "INSERT INTO exempt VALUES ('u_...', 'tester', datetime('now'))"

# pull one day for the aggregator
curl -fsS -H "Authorization: Bearer $L3_EXPORT_TOKEN" "https://l3.ponia.org/v1/export?day=2026-12-25" -o 2026-12-25.jsonl.gz
```

## Rollback

`npx wrangler rollback` returns to the previous Worker version. D1 Time Travel restores the
database to any minute of the last 30 days: `npx wrangler d1 time-travel restore ponia_l3 --timestamp <ISO time>`.

## Tests

```sh
./test.sh                              # simulated D1, every case, plus the schema contract check
./test.sh remote https://l3.ponia.org  # against the deployed Worker
```

The contract check runs ajv on PoniaIdent's schema and the Worker on the same cases; they must
agree, and every exported line must validate against `l3-export-v1.json`. When PoniaIdent's
`prototype/tools/l3_pull.py` is present, the local run also pulls the day and the withdrawal list
with it and requires zero invalid lines. Set `L3_SCHEMA` (and `L3_PULL`) when PoniaIdent is not
checked out next to this repo.
