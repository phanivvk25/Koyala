locals {
  plain_env = merge(
    {
      KOYALA_LLM_PROVIDER = var.llm_provider
      KOYALA_RISK_JUDGE   = var.risk_judge
      KOYALA_SMS_PROVIDER = var.sms_provider
      # Cloud Run's front end is the one proxy in front of the app (rate limits by IP).
      KOYALA_PROXY_HOPS = "1"
    },
    var.environment == "production" ? { KOYALA_ENV = "production" } : {},
  )
  secret_env = {
    KOYALA_DATABASE_URL   = "database-url"
    KOYALA_MASTER_KEY     = "master-key"
    KOYALA_JWT_SECRET     = "jwt-secret"
    KOYALA_PHONE_HMAC_KEY = "phone-hmac-key"
  }
  uses_anthropic = var.llm_provider == "anthropic" || var.risk_judge == "anthropic"
  api_secret_env = merge(
    local.secret_env,
    { KOYALA_PARTNER_TOKEN = "partner-token" },
    # Only once Claude is chosen: the secret has no value until you add one, and
    # Cloud Run refuses to start a revision that points at a missing version.
    local.uses_anthropic ? { ANTHROPIC_API_KEY = "anthropic-api-key" } : {},
  )
  sql_connection = google_sql_database_instance.koyala.connection_name

  # name => command. The image is set by the deploy workflow.
  jobs = {
    migrate           = ["python", "-m", "koyala.db.migrate"]
    sweep-escalations = ["python", "-m", "koyala.jobs", "sweep-escalations"]
    send-follow-ups   = ["python", "-m", "koyala.jobs", "send-follow-ups"]
    purge-otps        = ["python", "-m", "koyala.jobs", "purge-otps"]
  }
  # name => cron (Asia/Kolkata). migrate runs only on deploy.
  schedules = {
    sweep-escalations = "* * * * *"
    send-follow-ups   = "*/5 * * * *"
    purge-otps        = "17 * * * *"
  }
}

resource "google_cloud_run_v2_service" "api" {
  name                = "koyala-api"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account                  = google_service_account.api.email
    max_instance_request_concurrency = 40
    timeout                          = "60s"

    scaling {
      min_instance_count = var.api_min_instances
      max_instance_count = var.api_max_instances
    }

    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [local.sql_connection]
      }
    }

    containers {
      image = local.bootstrap_image

      ports {
        container_port = 8000
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        cpu_idle          = true # CPU billed only while handling requests
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = local.plain_env
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.api_secret_env
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = local.all_secret_ids[env.value]
              version = "latest"
            }
          }
        }
      }

      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }

      startup_probe {
        http_get {
          path = "/healthz"
        }
        initial_delay_seconds = 2
        period_seconds        = 3
        failure_threshold     = 10
      }

      liveness_probe {
        http_get {
          path = "/healthz"
        }
        period_seconds = 30
      }
    }
  }

  lifecycle {
    # Deploys change the image; Terraform owns everything else.
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }

  depends_on = [
    google_secret_manager_secret_iam_member.runtime,
    google_secret_manager_secret_version.generated,
    google_project_iam_member.runtime_sql_client,
  ]
}

# Public API: the app does its own authentication.
resource "google_cloud_run_v2_service_iam_member" "public" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_job" "job" {
  for_each            = local.jobs
  name                = "koyala-${each.key}"
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account = google_service_account.jobs.email
      max_retries     = 1
      timeout         = "600s"

      volumes {
        name = "cloudsql"
        cloud_sql_instance {
          instances = [local.sql_connection]
        }
      }

      containers {
        image   = local.bootstrap_image
        command = each.value

        resources {
          limits = {
            cpu    = "1"
            memory = "512Mi"
          }
        }

        dynamic "env" {
          for_each = local.plain_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = local.all_secret_ids[env.value]
                version = "latest"
              }
            }
          }
        }

        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }

  depends_on = [
    google_secret_manager_secret_iam_member.runtime,
    google_secret_manager_secret_version.generated,
    google_project_iam_member.runtime_sql_client,
  ]
}

# The scheduler's account may start the scheduled jobs (and nothing else).
resource "google_cloud_run_v2_job_iam_member" "scheduler_invoke" {
  for_each = local.schedules
  name     = google_cloud_run_v2_job.job[each.key].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_cloud_scheduler_job" "job" {
  for_each         = local.schedules
  name             = "koyala-${each.key}"
  region           = var.region
  schedule         = each.value
  time_zone        = "Asia/Kolkata"
  attempt_deadline = "60s"

  retry_config {
    retry_count = 0 # the next run is at most a few minutes away
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.job[each.key].name}:run"

    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }

  depends_on = [google_cloud_run_v2_job_iam_member.scheduler_invoke]
}
