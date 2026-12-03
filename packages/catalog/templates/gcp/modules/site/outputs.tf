output "site_addresses" {
  description = "Address of each static site."
  value       = { for k, v in google_compute_global_address.site : k => v.address }
}

output "site_buckets" {
  description = "Bucket of each static site."
  value       = { for k, v in google_storage_bucket.site : k => v.name }
}
