output "network_id" {
  description = "The network. Waits for private service access when it is used."
  value       = google_compute_network.this.id
  depends_on  = [google_service_networking_connection.services]
}

output "subnet_ids" {
  description = "Subnet id by tier node."
  value       = { for k, v in google_compute_subnetwork.this : k => v.id }
}
