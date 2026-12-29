# Application secrets in Secret Manager, replicated only within the region.
#
# Generated values are also stored in Terraform state: keep the state bucket
# private (README.md, step 2). The master key should later move to Cloud KMS
# (docs/04 §9).

resource "random_bytes" "master_key" {
  length = 32
}

resource "random_password" "jwt" {
  length  = 64
  special = false
}

resource "random_password" "phone_hmac" {
  length  = 64
  special = false
}

resource "random_password" "partner_token" {
  length  = 32
  special = false
}

locals {
  generated_secrets = {
    "master-key"     = random_bytes.master_key.base64
    "jwt-secret"     = random_password.jwt.result
    "phone-hmac-key" = random_password.phone_hmac.result
    "partner-token"  = random_password.partner_token.result
    "database-url"   = local.database_url
  }
  # Created empty; add the value yourself (README.md, step 5).
  manual_secrets = ["anthropic-api-key"]
}

resource "google_secret_manager_secret" "generated" {
  for_each  = local.generated_secrets
  secret_id = "koyala-${each.key}"

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  depends_on = [google_project_service.enabled]
}

resource "google_secret_manager_secret_version" "generated" {
  for_each    = local.generated_secrets
  secret      = google_secret_manager_secret.generated[each.key].id
  secret_data = each.value
}

resource "google_secret_manager_secret" "manual" {
  for_each  = toset(local.manual_secrets)
  secret_id = "koyala-${each.key}"

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  depends_on = [google_project_service.enabled]
}

locals {
  all_secret_ids = merge(
    { for k, s in google_secret_manager_secret.generated : k => s.secret_id },
    { for k, s in google_secret_manager_secret.manual : k => s.secret_id },
  )
}
