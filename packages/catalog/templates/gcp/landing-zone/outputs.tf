output "project_ids" {
  description = "Put each one in project_id of that environment's terraform.tfvars."
  value       = { for k, p in google_project.environment : k => p.project_id }
}
