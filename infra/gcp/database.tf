# PostgreSQL 16 in the region. No authorised networks: the only way in is the Cloud
# SQL connector, which Cloud Run uses over a Unix socket with IAM (no VPC connector
# needed, which keeps the bill down).
resource "google_sql_database_instance" "koyala" {
  name                = "koyala-${var.environment}"
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = true

  settings {
    tier              = var.db_tier
    edition           = "ENTERPRISE"
    availability_type = var.db_high_availability ? "REGIONAL" : "ZONAL"
    disk_type         = "PD_SSD"
    disk_size         = 10
    disk_autoresize   = true

    ip_configuration {
      ipv4_enabled = true
      ssl_mode     = "ENCRYPTED_ONLY"
    }

    backup_configuration {
      enabled                        = true
      location                       = var.region # backups stay in India too
      start_time                     = "20:30"    # 02:00 IST
      point_in_time_recovery_enabled = true
      transaction_log_retention_days = 7
      backup_retention_settings {
        retained_backups = 14
      }
    }

    maintenance_window {
      day  = 7  # Sunday
      hour = 21 # 02:30 IST
    }

    insights_config {
      query_insights_enabled  = true
      record_application_tags = false
      record_client_address   = false
    }
  }

  depends_on = [google_project_service.enabled]
}

resource "google_sql_database" "koyala" {
  name     = "koyala"
  instance = google_sql_database_instance.koyala.name
}

resource "random_password" "db" {
  length  = 32
  special = false # goes into a URL unescaped
}

resource "google_sql_user" "koyala" {
  name     = "koyala"
  instance = google_sql_database_instance.koyala.name
  password = random_password.db.result
}

locals {
  database_url = join("", [
    "postgresql+psycopg://koyala:${random_password.db.result}@/koyala",
    "?host=/cloudsql/${google_sql_database_instance.koyala.connection_name}",
  ])
}
