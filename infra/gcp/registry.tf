resource "google_artifact_registry_repository" "koyala" {
  location      = var.region
  repository_id = "koyala"
  format        = "DOCKER"
  description   = "Koyala container images"

  # Keep the 10 most recent images; delete older ones to save storage.
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 10
    }
  }
  cleanup_policies {
    id     = "delete-old"
    action = "DELETE"
    condition {
      older_than = "2592000s" # 30 days
    }
  }

  depends_on = [google_project_service.enabled]
}

locals {
  image_repo = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.koyala.repository_id}/api"
  # Placeholder until the first GitHub Actions deploy pushes the real image.
  bootstrap_image = "us-docker.pkg.dev/cloudrun/container/hello"
}
