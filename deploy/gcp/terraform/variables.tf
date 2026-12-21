variable "project_id" {
  description = "Google Cloud project id."
  type        = string
}

variable "region" {
  description = "Sydney keeps compute and the secret in Australia."
  type        = string
  default     = "australia-southeast1"
}

variable "zone" {
  type    = string
  default = "australia-southeast1-b"
}

variable "github_repository_id" {
  description = "Numeric id of github.com/mridungeorge/Cloudforge; it survives renames."
  type        = string
  default     = "1483369858"
}

variable "domain" {
  description = "Public name of the app, such as cloudforge.example.com. Empty skips the uptime check and DNS."
  type        = string
  default     = ""
}

variable "alert_email" {
  description = "Where uptime and budget alerts go. Empty sends no alerts."
  type        = string
  default     = ""
  sensitive   = true # kept out of plan output, which a public repository's logs show
}

variable "billing_account" {
  description = "Billing account id (XXXXXX-XXXXXX-XXXXXX) for the budget. Empty skips the budget."
  type        = string
  default     = ""
  sensitive   = true
}

variable "budget_amount" {
  description = "Monthly budget in the billing account's currency."
  type        = number
  default     = 100
}

variable "budget_currency" {
  description = "Must match the billing account's currency."
  type        = string
  default     = "AUD"
}

variable "manage_dns" {
  description = "Create a Cloud DNS zone for the domain. The registrar must then use its name servers."
  type        = bool
  default     = false
}

variable "database_tier" {
  description = "Cloud SQL machine. db-f1-micro is the cheapest; db-g1-small is the next size."
  type        = string
  default     = "db-f1-micro"
}

variable "database_password_version" {
  description = "Raise by one to give the database a new password."
  type        = number
  default     = 1
}

variable "machine_type" {
  description = "8 GB: one export sandbox may use 4 GB (apps/api/cloudforge/generate/pipeline.py)."
  type        = string
  default     = "e2-standard-2"
}
