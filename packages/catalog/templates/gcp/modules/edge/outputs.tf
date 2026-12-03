output "api_endpoints" {
  description = "Host name of each API."
  value       = { for k, v in google_api_gateway_gateway.this : k => v.default_hostname }
}

output "load_balancer_addresses" {
  description = "Public address by load balancer node."
  value       = { for k, v in google_compute_global_address.this : k => v.address }
}

output "name_servers" {
  description = "Name servers by DNS zone node."
  value       = { for k, v in google_dns_managed_zone.this : k => v.name_servers }
}
