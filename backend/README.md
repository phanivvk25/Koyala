# Koyala backend (MVP scaffold)

Python/FastAPI implementation of the safety-critical core described in
[`docs/04-TDD-Technical-Design.md`](../docs/04-TDD-Technical-Design.md).

## What's here

| Module | Purpose | Spec |
|---|---|---|
| `koyala/safety/` | Risk lexicon, risk aggregation (tiers 0–4), sticky risk state, crisis templates, helpline directory | AI Spec §4, Safety Protocol §4–6 |
| `koyala/dialogue/` | Per-turn orchestrator, LLM provider interface, system prompt, output guard, intent | TDD §4, AI Spec §5–6 |
| `koyala/protocols/` | Deterministic exercise engine (YAML-defined) | TDD §7.3 |
| `koyala/assessments/` | PHQ-9 / GAD-7 / WHO-5 scoring, PHQ-9 item-9 flag | PRD FR-ONB-06/09 |
| `koyala/api/` | REST API v1 | TDD §7.1 |
| `koyala/auth/` | Anonymous sign-up, phone OTP sign-in (no email), JWT access tokens, rotating refresh tokens with reuse detection | PRD FR-ONB-04, TDD §9 |
| `koyala/db/` | PostgreSQL schema, Alembic migrations, SQL stores, envelope encryption | TDD §6, §9 |
| `koyala/content/` | Crisis templates, helplines, exercises (**placeholder — needs clinical approval**) | Safety Protocol §5 |

## Safety guarantees enforced in code (and tested)

- Risk is assessed on **every** message before any response is generated.
- Tier ≥ 3 returns an approved crisis template; **the LLM is never called**.
- Tier 2 forces a risk-exploration response with helplines attached.
- A failing risk detector **fails safe** to tier 2.
- High risk is sticky (floored for 72 h); PHQ-9 item 9 > 0 floors risk for 14 days.
- Every LLM reply passes the output guard (diagnosis, dosage, human claims, URLs, unapproved numbers); regenerate once, then safe fallback.
- LLM outage → fallback template with helplines.

## Follow-up check-ins

`python -m koyala.jobs send-follow-ups` (run every 5 minutes):

- Sends a check-in to each user whose follow-up is due: 24 h after a tier-2 turn,
  12 h after tier ≥ 3 (Safety Protocol §9). The check-in is an in-app message
  (`GET /v1/check-ins`, `POST /v1/check-ins/{id}/ack`) plus a push notification
  whose text never mentions risk ("Checking in on you").
- A tier ≥ 3 check-in still unanswered after 24 h pages on-call once.
- Check-in wording lives in `content/crisis_templates.yaml` (`followup_t2`,
  `followup_t3`) — placeholder, needs clinical approval.
- `LogNotifier` is a placeholder until FCM/APNs push is set up. Not yet built:
  the protocol's daily repeat for 3 days after tier ≥ 3.

## Privacy: export and deletion

| Endpoint | Purpose |
|---|---|
| `GET /v1/privacy/export` | Everything stored about the user, decrypted, as a JSON download (`no-store`) |
| `POST /v1/privacy/delete-account {"confirm": "DELETE"}` | Erase the account and all its data immediately |

- Export covers chat history, check-ins, assessments, mood logs, journal (incl. private),
  safety plan, risk state, risk events and counsellor requests.
- Deletion removes every row for the user across all tables in one transaction;
  the user's access and refresh tokens stop working at once.
- **Legal to confirm:** TDD §12 proposed keeping risk events and audit logs for
  7 years; deletion currently removes them too.

## Risk evaluation

```bash
python -m koyala.evals.risk_eval            # markdown report on the starter set
python -m koyala.evals.risk_eval my.jsonl   # any labelled set (see evals/data/README.md)
python -m koyala.evals.risk_eval --enforce-gates   # exit 1 unless release gates pass
```

Reports high-risk recall (gate ≥ 95%), imminent miss rate (gate ≤ 1%), false
alarms, per-language and per-style recall, the confusion matrix and every missed
message. CI writes the report to the job summary.

**Current result on the synthetic starter set: the lexicon fails every release
gate** (≈ 52% high-risk recall; 64% of imminent messages missed; 0% of coded
phrasing such as "kms"). The starter set was written by engineering and is not a
clinical measure — a clinician-labelled golden set and a trained classifier (C4)
are required before launch. `tests/test_risk_eval.py` pins today's numbers as a
no-regression floor.

### LLM risk judge (optional)

`KOYALA_RISK_JUDGE=anthropic` adds a Claude-based second opinion on risk
(`koyala/safety/judge.py`, AI Model Spec C5):

- Runs on every message the lexicon did not already place at tier ≥ 3, with
  PII-redacted text and the last 4 messages as context; structured JSON output.
- **Raise-only**: combined by `max()`, so it can never lower a lexicon or floor tier.
- Error, timeout, refusal or bad output → assessor fails safe to tier 2.
- Adds one model call (low effort) per message: expect added latency and cost.

Measure it before enabling: `python -m koyala.evals.risk_eval --judge`
(needs Anthropic credentials). Judge on a set its prompt was **not** written
against — the starter set was written by the same author, so its numbers will be
optimistic.

## Languages

English, Hindi (`hi`) and Telugu (`te`). Set the session's `language` when creating it
(`POST /v1/sessions {"language": "te"}`); other codes are rejected.

- Crisis and follow-up templates, buttons, system replies and exercises exist in all three
  (`koyala/content/`). Hindi and Telugu are **draft translations** awaiting native-speaker
  clinical review, like the English (`approved: false`).
- Fixed texts follow the script the user writes in: a message in Telugu script gets the
  Telugu crisis template even in an English session (`koyala/dialogue/language.py`).
  Romanised Hindi/Telugu can't be told from English by script, so they use the session's
  language.
- The model is told the chosen language and to reply in the language and script of the
  user's latest message, including romanised and code-mixed text.
- Risk lexicon, exercise/stop intents and the output guard cover Hindi and Telugu in native
  script and romanised. Indirect phrasings are mostly missed by the lexicon (see the risk
  eval); that needs the judge and a trained classifier.

## Authentication

```
POST /v1/auth/anonymous            → {user_id, access_token, refresh_token, expires_in}
POST /v1/auth/otp/request {phone, language} → 202 {request_id, phone (masked), expires_in}
POST /v1/auth/otp/verify  {request_id, code} → token pair (account created on first sign-in)
POST /v1/auth/refresh  {refresh_token} → new pair (old refresh token is consumed)
POST /v1/auth/logout   {refresh_token} → 204, revokes that sign-in's tokens
```

Two ways in, no email and no password:
- **Anonymous**: nothing asked. Data stays on that device's sign-in.
- **Phone OTP** (Indian mobiles, +91): a 6-digit code by SMS, valid 5 minutes, 5 guesses,
  single use. Rate limits: one code per 30 s and 5 per hour per number, 20 per hour per
  IP (429 with `Retry-After`). Behind a load balancer set `KOYALA_PROXY_HOPS` (1 on Cloud
  Run) so the IP comes from `X-Forwarded-For` without trusting client-forged entries. Same response whether or not the number has an account.
  Sending the verify call *with* an anonymous account's bearer token adds the phone to
  that account, keeping its history; a number already on another account gets 409.
- The phone number is never stored: accounts hold an HMAC of it
  (`KOYALA_PHONE_HMAC_KEY`) for lookup and a masked form (`+91 ••••••3210`) for display.
  Codes are stored only as HMACs and purged after 24 h (`python -m koyala.jobs purge-otps`).
  Deleting the account frees the number.
- `KOYALA_SMS_PROVIDER=log` (default) writes codes to the log for development and is
  refused when `KOYALA_ENV=production`. A real provider plugs in as an `SmsSender`
  (`koyala/auth/otp.py`) plus one line in `koyala/main.py:_default_sms`.

- User endpoints require `Authorization: Bearer <access_token>`; the user id always
  comes from the token.
- Access tokens: HS256 JWT, 15 minutes. Refresh tokens: opaque, 30 days, single use,
  stored only as SHA-256 hashes. Replaying a used refresh token revokes its whole
  family (that device's sign-in) and returns 401.
- `KOYALA_JWT_SECRET` (≥ 32 bytes) is required with a database; without one a random
  dev secret is generated at startup.
- `KOYALA_PHONE_HMAC_KEY` (≥ 32 chars) is required with a database. Changing it
  orphans every phone-linked account, so treat it like the master key.
- Not yet: an SMS provider integration; rate limiting on anonymous sign-up (planned
  at the API gateway, TDD §3).

## Run with Docker (whole stack)

```bash
./scripts/dev-env.sh          # once, from the repo root: writes .env with local-only secrets
docker compose up --build     # db + migrations + API + background jobs
```

Then open http://localhost:8000/docs. Ports are bound to `127.0.0.1` only.

| Service | What it does |
|---|---|
| `db` | PostgreSQL 16 (data in the `koyala-db` volume) |
| `migrate` | Applies migrations, then exits |
| `api` | The API on port 8000 (`koyala-api:dev` image) |
| `jobs` | `python -m koyala.jobs scheduler`: escalation sweep every minute, follow-ups every 5 minutes |

Useful commands:

```bash
docker compose logs -f api jobs        # follow logs
docker compose down                    # stop (keeps data)
docker compose down -v                 # stop and delete all local data
```

To use Claude instead of the offline stub, set `KOYALA_LLM_PROVIDER=anthropic` and
`ANTHROPIC_API_KEY` in `.env`, then `docker compose up -d`.
Local Docker is for **synthetic test data only**.

## Run

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q
uvicorn koyala.main:app --reload   # needs: pip install uvicorn
```

### Using PostgreSQL

Without `KOYALA_DATABASE_URL` the app uses in-memory storage (lost on restart).

```bash
docker compose up -d db                       # from the repo root
cp .env.example .env && set -a && . ./.env && set +a
export KOYALA_MASTER_KEY=$(python -c "from koyala.db.crypto import Crypto; print(Crypto.generate_key())")
python -m koyala.db.migrate                   # apply migrations
uvicorn koyala.main:app --reload
```

| Table | Contents |
|---|---|
| `users` | User id + per-user data key (wrapped by the master key) |
| `chat_sessions` | Session metadata; active exercise state (**encrypted**) |
| `messages` | Conversation history (**encrypted**, AES-256-GCM, bound to the user) |
| `risk_states` | Sticky risk floor, PHQ-9 floor, follow-up due time |
| `risk_events` | Audit trail of tier ≥ 2 turns (tier + categories, no content) |
| `refresh_tokens` | Hashed refresh tokens, families, expiry/use/revocation |
| `escalations` | Counsellor handoff requests, status, SLA (callback number **encrypted**) |
| `user_records` | Assessments, mood logs, journal, safety plan (**encrypted** payload) |

Schema changes: edit `koyala/db/models.py`, then
`alembic revision --autogenerate -m "..."` and review the generated file.
Tests check the migrations match the models, on SQLite always and on
PostgreSQL when `KOYALA_TEST_DATABASE_URL` is set (CI does this).

### Using Claude as the model

```bash
export KOYALA_LLM_PROVIDER=anthropic     # default is "stub" (offline)
export ANTHROPIC_API_KEY=...              # or an `ant auth login` profile
export KOYALA_LLM_MODEL=claude-opus-5-5   # optional (default)
export KOYALA_LLM_EFFORT=medium           # optional: low | medium | high
```

- Text is PII-redacted (emails, phones, URLs, Aadhaar/PAN-like IDs) before it is sent.
- Server-side refusal fallback (`fallbacks: "default"`) is enabled.
- Any API error, timeout, refusal or empty reply → safe fallback template with helplines.
- Before production: confirm data-retention terms with Anthropic and data-transfer
  compliance under DPDP (docs/07 §7).

## Not yet production-ready

- **Auth**: anonymous and phone OTP sign-in; the SMS provider integration is still to do.
- **Storage**: PostgreSQL supported; master key is an env var and should move to a cloud KMS. Backups still hold deleted data until they roll off (TDD §12: ≤ 35 days).
- **LLM**: Claude provider available. Names are redacted when introduced with a cue ("my name is…", "my husband…", "mera naam…", "నా పేరు…") and then everywhere in the conversation; bare names and place names still need an NER model.
- **Risk classifier (C4)**: interface only; lexicon is a placeholder needing clinical/linguistic review.
- **Content**: all crisis text, helplines and exercises must be clinically approved and verified.
