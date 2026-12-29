# Deployment

Koyala deploys to **Google Cloud, asia-south1 (Mumbai)** with Terraform. Full steps: [`infra/gcp/README.md`](https://github.com/phanivvk25/Koyala/blob/main/infra/gcp/README.md).

| Piece | Service |
|---|---|
| API | Cloud Run `koyala-api`, scales to zero |
| Database | Cloud SQL PostgreSQL 16, private to the Cloud SQL connector, backups + 7-day point-in-time recovery |
| Background jobs | Cloud Run jobs started by Cloud Scheduler: escalation sweep (1 min), follow-ups (5 min), sign-in code purge (hourly) |
| Secrets | Secret Manager, replicated only in asia-south1 |
| CI/CD | GitHub Actions `deploy` workflow over Workload Identity Federation (no stored keys): build → migrate → deploy → health check |

Staging costs roughly **USD 15–25 a month** at low traffic, before Claude API usage.

## Order of operations

1. `terraform apply` (creates everything; the API starts on a placeholder image).
2. Copy `terraform output github_variables` into GitHub repository **variables**, then run the deploy workflow.
3. Optional: add the Anthropic key to `koyala-anthropic-api-key`, then set `llm_provider = "anthropic"`.
4. When the SMS provider is integrated: set `sms_provider` to it, then `environment = "production"`.
