# ADR 0013: The audit trail, the restricted database role, and the API in front of them

**Status:** accepted (week 6).

## Context

The comparison work in week 5 moved the project's value onto the reviewer: the system proposes, a named person decides, and the decision has to be on a record that can be trusted afterwards. Until now a decision was a row in `claim_review`, written by a command-line tool as whoever typed a name, by a database user who owned every table.

## Decision

**1. One table of events, written once.** `audit_event` holds one row per act: a draft created, a claim accepted, edited or rejected, a draft exported. Each row copies in what it needs to be read alone (who, when, which draft and claim, model, prompt hash, cited passages, the text before and after, the reason). It has no foreign keys, so nothing that happens to other rows can remove or block an event.

**2. Three protections, each for a different threat.**

| Protection | Stops | Does not stop |
|---|---|---|
| A trigger refuses UPDATE, DELETE and TRUNCATE | anyone changing history by ordinary SQL, the owner included | an owner who first switches the trigger off |
| The service works as `clinscribe_app`, which may SELECT and INSERT and nothing else, on any table | a bug or an injected statement in the service changing or deleting anything | whoever holds the owner's login |
| A hash chain: each row stores SHA-256 of the previous row's hash followed by its own content | a change by the owner going unnoticed: `clinscribe audit verify` names the first bad event | a rewrite of every row from the change to the end |

For the last gap, each export quotes the number and hash of the event that recorded it. A copy of an export held elsewhere is an anchor the database owner cannot rewrite.

**3. One writer, inside the caller's transaction.** `audit.append` takes a database-wide advisory lock, reads the last row, assigns the next number and hash, and inserts. The lock is released when the transaction ends, so the event and the change it records are committed together or not at all, and two writers cannot chain to the same row. Numbers have no gaps, so a missing row is detectable. The time is the database's clock, read under the lock.

**4. A decision is two rows in one transaction:** `claim_review` (what was decided, whose error it was, both texts) and one `audit_event`. Edit and reject need a reason. A claim that disagrees with its source needs a stated cause. Nothing is updated: an edit adds a new claim that points at the one it replaces, and the new wording goes through the gate, because an edited claim is a new claim. The state a screen shows (pending, accepted, edited, rejected, removed) is computed from these rows each time.

**5. An API is the only way in.** FastAPI, built by `create_app` from its parts so tests supply a test database and a stand-in drafter. Every route except `/health` and `/login` needs a signed token; each action needs a role (author, reviewer, auditor). Passwords are scrypt hashes in configuration; tokens are signed with HMAC-SHA256 under a server secret and expire. There is no "accept all" route and no route that approves a draft as a whole. An export contains only what a person approved and says how many criteria it left out.

**6. The role is switched to, not logged in as.** Locally and in CI the service connects as the owner and immediately runs `SET ROLE clinscribe_app`. This tests the grants without managing a second password. It is not a security boundary against someone who can run arbitrary SQL on that connection (they could `RESET ROLE`); the deployment gives the role its own login.

## Consequences

- Accept, edit and reject each write exactly one event, tested through the API. Twenty concurrent writers leave one unbroken chain. A change made by the owner with the trigger off is found at the right event, as is a recomputed hash and a removed row.
- Drafts made by evaluation runs carry no actor and write no event; only drafts requested through the API do.
- Event details may not contain fractions: the database can return `1.50` as `1.5`, which would make an honest row fail verification. They are written as text.
- Differences from the plan: IDs are integers, not UUIDs, as everywhere else in the schema; there is no per-claim `CLAIM_VERIFIED` event, since the gate's result is already stored with each claim and summarised in `DRAFT_CREATED`; `review_status` is computed, not stored.
- Not done here: rate limiting on login; an external anchor for the chain head beyond exports; a user table. The first two belong with deployment.

## Addendum: guests

A demo server (`CLINSCRIBE_DEMO_MODE=true`) gives a visitor without an account a token under a random name that starts with `guest-`. A guest holds every role, and the service narrows each one to drafts that guest made: they cannot open, decide on, export or read the audit events of anyone else's draft. Example drafts, made by the user `example`, can be read by any guest and changed by none. Their decisions go into the same audit trail as everyone's, under their guest name, so the chain has no second class of event.

Two limits bound the cost: drafts per visitor per day, and dollars for all guests per day. The first is a courtesy, since a visitor can come back under a new name. The second is the real stop. Both are checked before any model is called. No configured user may have a name beginning `guest-`.
