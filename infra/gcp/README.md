# Koyala on Google Cloud (Terraform)

Everything runs in **asia-south1 (Mumbai)**: the database, its backups, secrets and images, so user data stays in India (DPDP).

```
                 ┌──────────────── asia-south1 ────────────────┐
  App ──HTTPS──▶ │ Cloud Run: koyala-api (0–3 instances)        │
                 │      │ Unix socket (IAM, TLS)                │
                 │      ▼                                       │
                 │ Cloud SQL PostgreSQL 16 ◀── Cloud Run jobs   │
                 │      (backups + 7-day PITR)    ▲             │
                 │ Secret Manager                 │             │
                 │ Artifact Registry       Cloud Scheduler      │
                 └──────────────────────────────────────────────┘
  GitHub Actions ──(Workload Identity, no keys)──▶ build, migrate, deploy
```

| Resource | What it is |
|---|---|
| `koyala-api` | Cloud Run service. Scales to zero, CPU billed only during requests. Public; the app does its own auth |
| `koyala-migrate` | Cloud Run job, run by every deploy before the new API version goes live |
| `koyala-sweep-escalations`, `koyala-send-follow-ups`, `koyala-purge-otps` | Cloud Run jobs started by Cloud Scheduler: every minute, every 5 minutes, hourly |
| `koyala-<env>` | Cloud SQL PostgreSQL 16. No authorised networks: reachable only through the Cloud SQL connector, with TLS enforced |
| `koyala-*` secrets | Master key, JWT secret, phone HMAC key, partner token, database URL (generated) and the Anthropic API key (you add it) |
| Service accounts | `koyala-api`, `koyala-jobs` (each reads only its own secrets), `koyala-scheduler` (may only start the jobs), `koyala-deployer` (GitHub) |
| Workload Identity pool `github` | Only `phanivvk25/Koyala` on `main` can deploy. No service-account key exists anywhere |

## Rough monthly cost (staging, low traffic)

| | ≈ USD / month |
|---|---|
| Cloud SQL db-f1-micro + 10 GB SSD + backups | 10–14 |
| Cloud Run API (scales to zero; free tier covers light use) | 0–5 |
| Cloud Run jobs (~52,000 short runs/month, mostly the escalation sweep every minute) | 2–6 |
| Cloud Scheduler (3 jobs; 3 free per billing account) | 0 |
| Secret Manager, Artifact Registry | < 1 |
| **Total** | **≈ 15–25** |

The Claude API is billed separately and will usually cost more than hosting. Set `billing_account` to get a budget alert. Before launch, turn on `db_high_availability` (roughly doubles the database cost) and consider `api_min_instances = 1` so the first request doesn't wait for a cold start.

## Set-up

You need the `gcloud` CLI and Terraform ≥ 1.6, and a GCP project with billing enabled.

**1. Sign in**
```bash
gcloud auth login
gcloud auth application-default login
gcloud config set project <PROJECT_ID>
```

**2. Create a private bucket for Terraform state** (one time). The state holds the generated secrets, so keep it private and versioned:
```bash
gcloud storage buckets create gs://<PROJECT_ID>-tfstate --location=asia-south1 \
  --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update gs://<PROJECT_ID>-tfstate --versioning
```

**3. Apply**
```bash
cd infra/gcp
cp terraform.tfvars.example terraform.tfvars   # set project_id
terraform init -backend-config="bucket=<PROJECT_ID>-tfstate"
terraform apply
```
The first apply takes about 10–15 minutes (Cloud SQL is the slow part). The API starts with a placeholder "hello" image, and the scheduled jobs fail until the first deploy, so do step 4 straight away.

**4. Connect GitHub.** Copy the values from `terraform output github_variables` into GitHub → Settings → Secrets and variables → Actions → **Variables** (not secrets; none of them is sensitive). Then run the **deploy** workflow (Actions → deploy → Run workflow), or push to `main`. It builds the image, runs migrations, deploys the API, checks `/healthz` and updates the jobs. Merge the phone sign-in PR first: the `purge-otps` job needs it.

**5. Optional: use Claude.** Add the key **first**, then set `llm_provider = "anthropic"` (and `risk_judge = "anthropic"` if wanted) and apply:
```bash
printf '%s' "$ANTHROPIC_API_KEY" | gcloud secrets versions add koyala-anthropic-api-key --data-file=-
```
The key is only wired into the API when one of those is `anthropic`; pointing at the secret before it has a value would stop Cloud Run from starting the new revision.

**6. Going to production.** When the SMS provider is integrated, set `sms_provider` to it and `environment = "production"`. Production refuses the development `log` sender, so this order matters.

## Day to day

| Task | How |
|---|---|
| Deploy | Push to `main` (backend changes) or run the deploy workflow |
| Logs | `gcloud run services logs read koyala-api --region asia-south1` |
| Run a job now | `gcloud run jobs execute koyala-send-follow-ups --region asia-south1` |
| Roll back | Cloud Run console → koyala-api → Revisions → route traffic to the previous one |
| Connect to the database | `gcloud sql connect koyala-staging --user=koyala` (the password is in the `koyala-database-url` secret) |

## Notes and open items

- **Organisation policy:** if your organisation restricts `allUsers` (domain-restricted sharing), the public invoker binding fails. Allow it for this project, or put the API behind a load balancer.
- **Master key** is a Secret Manager secret for now; moving it to Cloud KMS (wrap/unwrap only) is the next hardening step (docs/04 §9).
- **Data residency:** the region is pinned for everything Terraform creates. The Claude API call itself leaves India unless Claude is used through an India region; confirm before real users (docs/07 §7).
- The provider lock file isn't committed (it was generated offline). Run `terraform providers lock -platform=linux_amd64 -platform=darwin_arm64` and commit it.
