#!/bin/sh
# Copies the library (trials, criteria, facts, embeddings) and the stored model answers
# from the local database to a hosted one. Run once, after `alembic upgrade head` has
# created the tables there.
#
#   REMOTE_DATABASE_URL='postgresql://user:password@host/dbname' sh scripts/push_corpus.sh
#
# The URL is read from the environment so that it is never written into a file here.
set -eu
: "${REMOTE_DATABASE_URL:?set REMOTE_DATABASE_URL to the hosted database (plain postgresql:// form)}"
LOCAL="${LOCAL_DATABASE:-clinscribe}"
pg_dump --data-only --no-owner --no-acl \
    -t ingest_run -t raw_study -t trial -t passage -t passage_fact -t passage_embedding -t llm_cache \
    "$LOCAL" | psql --quiet --single-transaction -v ON_ERROR_STOP=1 "$REMOTE_DATABASE_URL"
psql -At "$REMOTE_DATABASE_URL" -c "select 'registry records', count(*) from raw_study union all select 'trials', count(*) from trial union all select 'criteria', count(*) from passage union all select 'embeddings', count(*) from passage_embedding"
