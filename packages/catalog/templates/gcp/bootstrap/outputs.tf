output "state_bucket" {
  description = "Pass to terraform init as -backend-config=bucket=NAME."
  value       = google_storage_bucket.state.name
}
