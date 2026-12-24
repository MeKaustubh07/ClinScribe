# Deploying the public demo

The demo has two parts: the app (API plus review screen) on a host, and a PostgreSQL database with pgvector. Guests are limited to a few drafts each and a daily spending total ([ADR 0013](adr/0013-audit-trail-and-api.md), addendum).

Nothing secret goes in the repository. Keys go in the host's secret store; the database address is passed on the command line.

| Part | Free route (below) | Paid alternative |
|---|---|---|
| App | Streamlit Community Cloud, from the public GitHub repository | A container host: [Fly.io](#alternative-a-container-host) |
| Database | Neon free plan (the library is about 130 MB of its 1 GB) | The same |

## A. The database (once)

1. **Create a Neon project.** Copy the **direct** connection string, not the pooled one: the audit trail's writer takes a lock for the length of a transaction, which a pooler in transaction mode does not support.

2. **Create the tables, the restricted role and its grants.** From this repository, with the address as Neon gives it:

   ```bash
   CLINSCRIBE_DATABASE_URL='postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require' uv run alembic upgrade head
   psql 'postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require' -c 'GRANT clinscribe_app TO CURRENT_USER'
   ```

   The second line lets the service switch to the restricted role, which can read and add rows and cannot change or delete any.

3. **Copy the library** (trials, criteria, facts, embeddings and stored model answers) from the local database:

   ```bash
   REMOTE_DATABASE_URL='postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require' sh scripts/push_corpus.sh
   ```

   It is all or nothing, takes a few minutes, and prints the row counts at the end: 1,324 registry records, 1,324 trials, 24,056 criteria, 24,056 embeddings.

## B. The app on Streamlit Community Cloud

That host runs one Streamlit program from a GitHub repository. `streamlit_app.py` at the top of this repository is that program: it starts the API in a background thread of the same process, on a port only that machine can reach, and then shows the review screen. The screen still reaches the system through HTTP only, so roles, guest limits and the audit trail are the same as in the two-process setup.

1. Sign in at `share.streamlit.io` with GitHub and choose **Create app** from an existing repository.
2. Repository: this one. Branch: `main`. Main file path: `streamlit_app.py`.
3. Under **Advanced settings**, choose Python 3.12 and paste the secrets (TOML):

   ```toml
   CLINSCRIBE_DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require"
   CLINSCRIBE_API_SECRET = "48 or more random characters"
   CLINSCRIBE_DEMO_MODE = "true"
   CLINSCRIBE_LLM_PROVIDER = "anthropic"
   CLINSCRIBE_ANTHROPIC_API_KEY = "..."
   ```

   A random secret: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
4. Deploy. The first start installs the dependencies from `uv.lock` (the host uses the first dependency file it finds, and looks for that one first) and downloads two search models, which takes a few minutes.

## C. Example drafts

For guests to read when the day's budget is used up (about $0.50). Run locally, pointed at the hosted database, with the same model key in the local `.env`:

```bash
CLINSCRIBE_DATABASE_URL='postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require' CLINSCRIBE_LLM_PROVIDER=anthropic uv run clinscribe demo-examples
```

## Settings

Add any of these to the secrets to change the default.

| Setting | Default | Meaning |
|---|---|---|
| `CLINSCRIBE_DEMO_DAILY_USD` | 2.0 | Spending stop for all guests together, per day (UTC) |
| `CLINSCRIBE_DEMO_DRAFTS_PER_VISITOR` | 3 | Drafts one guest may make per day |
| `CLINSCRIBE_API_DRAFT_MODEL` | haiku | `haiku` (about $0.15 a draft with the threshold table, so the default daily total covers about 13) or `sonnet` (about $0.21, fewer criteria flagged) |
| `CLINSCRIBE_API_RERANK` | true | `false` leaves out the reranker, the largest thing in memory. Search is then a little less exact (0.42 to 0.37 on the retrieval measure) |
| `CLINSCRIBE_LLM_PROVIDER` | bedrock | `anthropic` or `bedrock`. Bedrock API keys expire after hours or days, so a standing demo should not depend on one |
| `CLINSCRIBE_API_USERS` | none | A named account next to the guests: run `uv run clinscribe api-user NAME --roles author,reviewer,auditor` locally and paste the JSON it prints as this value |

## What to expect

- **Memory:** the whole app peaked at about 500 MB while searching all 24 topics (measured on a Mac), against a host limit reported as roughly 1 GB. If the app is stopped for going over its limits, set `CLINSCRIBE_API_RERANK = "false"`.
- **The app sleeps when unused** and wakes on the next visit. Waking includes downloading the search models again, so the first page takes about a minute.
- **A draft takes two to three minutes** (151 seconds measured from a laptop far from the database).
- **The host's limits can change without notice.** Check its documentation.

## If something fails

| Symptom | Likely cause |
|---|---|
| "ClinScribe could not start: Set CLINSCRIBE_API_SECRET" | The secrets were not saved, or a name is misspelt |
| An error mentioning `SET ROLE` or "permission denied to set role" | The `GRANT clinscribe_app TO CURRENT_USER` line in step A.2 was not run. As a stopgap, set `CLINSCRIBE_API_DB_ROLE = ""`: the service then works as the database owner, without the restricted role's protection |
| "new ones cannot be made" in the logs, and drafting returns an error | No model key for the chosen provider |
| The app restarts while drafting | Memory: see above |

## Alternative: a container host

`Dockerfile`, `deploy/start.sh` and `fly.toml` run the two-process setup in one container, with the search models baked into the image, on a 2 GB machine that stops when idle. Fly.io bills for running time and needs a card.

```bash
fly launch --no-deploy --copy-config --name YOUR-APP-NAME
fly secrets set \
  CLINSCRIBE_DATABASE_URL='postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require' \
  CLINSCRIBE_API_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" \
  CLINSCRIBE_ANTHROPIC_API_KEY='...'
fly deploy
fly ssh console -C "uv run --no-sync clinscribe demo-examples"
```

## Not yet verified

- The single-process entry file was run on a laptop against the hosted Neon database: start-up, guest sign-in, all 24 searches, the restricted role and the chain check work. So do a full draft (34 criteria, $0.147), accepting a criterion and exporting. A run on the app host itself is still to do.
- The container image has not been built.
