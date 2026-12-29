# One service account per workload, each with only what it needs.

resource "google_service_account" "api" {
  account_id   = "koyala-api"
  display_name = "Koyala API (Cloud Run service)"
}

resource "google_service_account" "jobs" {
  account_id   = "koyala-jobs"
  display_name = "Koyala background jobs (Cloud Run jobs)"
}

resource "google_service_account" "scheduler" {
  account_id   = "koyala-scheduler"
  display_name = "Cloud Scheduler: starts Koyala jobs"
}

resource "google_service_account" "deployer" {
  account_id   = "koyala-deployer"
  display_name = "GitHub Actions deployer"
}

locals {
  runtime_accounts = {
    api  = google_service_account.api.email
    jobs = google_service_account.jobs.email
  }
  # Which secrets each runtime may read.
  runtime_secrets = {
    api  = ["master-key", "jwt-secret", "phone-hmac-key", "partner-token", "database-url", "anthropic-api-key"]
    jobs = ["master-key", "jwt-secret", "phone-hmac-key", "database-url"]
  }
  runtime_secret_pairs = merge([
    for who, ids in local.runtime_secrets : {
      for id in ids : "${who}/${id}" => { who = who, id = id }
    }
  ]...)
}

resource "google_secret_manager_secret_iam_member" "runtime" {
  for_each  = local.runtime_secret_pairs
  secret_id = local.all_secret_ids[each.value.id]
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${local.runtime_accounts[each.value.who]}"
}

resource "google_project_iam_member" "runtime_sql_client" {
  for_each = local.runtime_accounts
  project  = var.project_id
  role     = "roles/cloudsql.client"
  member   = "serviceAccount:${each.value}"
}

# Deployer: push images, update the service and jobs, and act as their accounts.
resource "google_artifact_registry_repository_iam_member" "deployer_push" {
  location   = google_artifact_registry_repository.koyala.location
  repository = google_artifact_registry_repository.koyala.name
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.deployer.email}"
}

resource "google_project_iam_member" "deployer_run" {
  project = var.project_id
  role    = "roles/run.developer"
  member  = "serviceAccount:${google_service_account.deployer.email}"
}

resource "google_service_account_iam_member" "deployer_act_as" {
  for_each           = local.runtime_accounts
  service_account_id = "projects/${var.project_id}/serviceAccounts/${each.value}"
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deployer.email}"
}

# --- Workload Identity Federation: GitHub Actions without a stored key ----------

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
  depends_on                = [google_project_service.enabled]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-oidc"
  display_name                       = "GitHub OIDC"

  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
  }
  # Only this repository's deploy branch can get a token at all.
  attribute_condition = "assertion.repository == \"${var.github_repository}\" && assertion.ref == \"refs/heads/${var.deploy_branch}\""

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account_iam_member" "github_deployer" {
  service_account_id = google_service_account.deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repository}"
}
