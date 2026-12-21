output "address" {
  description = "Point the domain's A record here."
  value       = google_compute_address.app.address
}

output "registry" {
  value = local.registry
}

output "github_variables" {
  description = "Add these under Settings > Secrets and variables > Actions > Variables."
  value = {
    GCP_APP_PROJECT_ID        = var.project_id
    GCP_APP_WORKLOAD_PROVIDER = google_iam_workload_identity_pool_provider.github.name
    GCP_APP_DEPLOY_ACCOUNT    = google_service_account.deployer.email
    GCP_APP_TERRAFORM_ACCOUNT = google_service_account.terraform.email
    GCP_APP_STATE_BUCKET      = "${var.project_id}-tfstate"
    CLOUDFORGE_DOMAIN         = var.domain
  }
}

output "name_servers" {
  description = "Only when manage_dns is on: set these at the domain's registrar."
  value       = try(google_dns_managed_zone.app[0].name_servers, [])
}
