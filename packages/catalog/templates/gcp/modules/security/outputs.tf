output "suffix" {
  description = "Stable suffix for unique names."
  value       = random_string.suffix.result
  depends_on  = [google_project_service.this]
}

output "project_number" {
  description = "Number of the project, used by Google's service agents."
  value       = data.google_project.this.number
}

output "service_accounts" {
  description = "Service account email by workload."
  value       = { for k, v in google_service_account.this : k => v.email }
}

output "members" {
  description = "IAM member string by workload."
  value       = { for k, v in google_service_account.this : k => v.member }
}

output "service_account_ids" {
  description = "Service account resource id by workload."
  value       = { for k, v in google_service_account.this : k => v.name }
}

output "secret_ids" {
  description = "Secret id by node."
  value       = { for k, v in google_secret_manager_secret.this : k => v.id }
}
