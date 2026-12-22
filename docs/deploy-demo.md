# Deploying the public demo

The demo is one container (API plus review screen) on Fly.io and a hosted PostgreSQL database with pgvector (Neon's free plan is enough: the library is about 130 MB). The machine stops when idle and starts on the next visit. Guests are limited to a few drafts each and a daily spending total ([ADR 0013](adr/0013-audit-trail-and-api.md), addendum).

Nothing secret goes in the repository. Keys are set as Fly secrets; the database address is passed on the command line.

## Once

1. **Database.** Create a Neon project (PostgreSQL 17 or later, a region near the app). Copy the **direct** connection string, not the pooled one: the audit trail's writer takes a lock for the length of a transaction, which a connection pooler in transaction mode does not support.

2. **Tables, role and grants.** From this repository, with the address in the SQLAlchemy form (`postgresql+psycopg://...`):

   ```bash
   CLINSCRIBE_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST/DBNAME?sslmode=require' uv run alembic upgrade head
   psql 'postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require' -c 'GRANT clinscribe_app TO CURRENT_USER'
   ```

   The second line lets the service switch to the restricted role, which can read and add rows and cannot change or delete any.

3. **The library.** Copy trials, criteria, facts, embeddings and stored model answers from the local database:

   ```bash
   REMOTE_DATABASE_URL='postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require' sh scripts/push_corpus.sh
   ```

4. **The app.** Install `flyctl`, sign in, then from this repository:

   ```bash
   fly launch --no-deploy --copy-config --name YOUR-APP-NAME
   fly secrets set \
     CLINSCRIBE_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST/DBNAME?sslmode=require' \
     CLINSCRIBE_API_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" \
     CLINSCRIBE_ANTHROPIC_API_KEY='...'
   fly deploy
   ```

5. **Example drafts**, for guests to read when the day's budget is used up (about $0.50):

   ```bash
   fly ssh console -C "uv run --no-sync clinscribe demo-examples"
   ```

## Settings

Set in `fly.toml` under `[env]`; change and `fly deploy`.

| Setting | Default | Meaning |
|---|---|---|
| `CLINSCRIBE_DEMO_DAILY_USD` | 2.0 | Spending stop for all guests together, per day (UTC) |
| `CLINSCRIBE_DEMO_DRAFTS_PER_VISITOR` | 3 | Drafts one guest may make per day |
| `CLINSCRIBE_DRAFT_MODEL` | haiku | `haiku` (about $0.09 a draft) or `sonnet` (about $0.21, fewer criteria flagged) |
| `CLINSCRIBE_LLM_PROVIDER` | anthropic | `anthropic` or `bedrock`. Bedrock API keys expire after hours or days, so a standing demo should not depend on one |

To add a named account for yourself next to the guests, run `uv run clinscribe api-user NAME --roles author,reviewer,auditor` locally and set the printed value as the secret `CLINSCRIBE_API_USERS`.

## What to expect

- **First visit after a quiet spell takes longer:** the machine starts and loads two search models.
- **A draft takes up to a minute.**
- **Cost:** the machine is billed while running; the model calls are bounded by the daily total above. Check the host's current prices before relying on any figure.
- **Checking the audit trail on the server:** `fly ssh console -C "uv run --no-sync clinscribe audit verify"`.

## Not yet verified

These files were written without a container runtime to hand: the image has not been built and the host configuration has not been run. Expect to fix small things on the first `fly deploy`.
