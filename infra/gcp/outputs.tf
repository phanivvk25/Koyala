output "api_url" {
  description = "Public URL of the API."
  value       = google_cloud_run_v2_service.api.uri
}

output "image_repository" {
  description = "Where the deploy workflow pushes images."
  value       = local.image_repo
}

output "github_variables" {
  description = "Set these as GitHub repository variables (Settings → Secrets and variables → Actions → Variables)."
  value = {
    GCP_PROJECT_ID       = var.project_id
    GCP_REGION           = var.region
    GCP_WIF_PROVIDER     = google_iam_workload_identity_pool_provider.github.name
    GCP_DEPLOYER_SA      = google_service_account.deployer.email
    GCP_IMAGE_REPOSITORY = local.image_repo
  }
}

output "sql_connection_name" {
  value = google_sql_database_instance.koyala.connection_name
}
