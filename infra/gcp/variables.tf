variable "project_id" {
  description = "GCP project ID to deploy into."
  type        = string
}

variable "region" {
  description = "Region for every resource. asia-south1 (Mumbai) keeps data in India (DPDP)."
  type        = string
  default     = "asia-south1"
}

variable "environment" {
  description = <<-EOT
    "staging" or "production". production sets KOYALA_ENV=production, which refuses
    development-only settings (e.g. SMS codes written to the log), so switch only once
    a real SMS provider is configured.
  EOT
  type        = string
  default     = "staging"

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be \"staging\" or \"production\"."
  }
}

variable "github_repository" {
  description = "owner/repo allowed to deploy through Workload Identity Federation."
  type        = string
  default     = "phanivvk25/Koyala"
}

variable "deploy_branch" {
  description = "Only workflows running on this branch may deploy."
  type        = string
  default     = "main"
}

variable "db_tier" {
  description = "Cloud SQL machine type. db-f1-micro is the cheapest (shared core); move up for real traffic."
  type        = string
  default     = "db-f1-micro"
}

variable "db_high_availability" {
  description = "Regional (HA) Cloud SQL. Roughly doubles the database cost; turn on before launch."
  type        = bool
  default     = false
}

variable "api_min_instances" {
  description = "0 = scale to zero (cheapest; first request after idle waits a few seconds)."
  type        = number
  default     = 0
}

variable "api_max_instances" {
  type    = number
  default = 3
}

variable "llm_provider" {
  description = "\"stub\" (offline) or \"anthropic\". With anthropic, add the API key to the anthropic-api-key secret."
  type        = string
  default     = "stub"
}

variable "risk_judge" {
  description = "\"off\" or \"anthropic\" (LLM risk judge; needs the API key)."
  type        = string
  default     = "off"
}

variable "sms_provider" {
  description = "KOYALA_SMS_PROVIDER. \"log\" only works in staging."
  type        = string
  default     = "log"
}

variable "billing_account" {
  description = "Billing account ID (XXXXXX-XXXXXX-XXXXXX) for a monthly budget alert. Empty = no budget."
  type        = string
  default     = ""
}

variable "monthly_budget_inr" {
  description = "Budget alert threshold in INR (alerts at 50%, 90% and 100%)."
  type        = number
  default     = 5000
}
