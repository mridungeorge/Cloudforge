output "api_endpoints" {
  description = "API addresses by node id."
  value       = { for k, v in azurerm_api_management.this : k => v.gateway_url }
}

output "api_ids" {
  description = "API Management ids by node id."
  value       = { for k, v in azurerm_api_management.this : k => v.id }
}

output "gateway_ids" {
  description = "Application gateway ids by node id."
  value       = { for k, v in azurerm_application_gateway.this : k => v.id }
}

output "public_addresses" {
  description = "Public address of each load balancer."
  value       = { for k, v in azurerm_public_ip.gateway : k => v.ip_address }
}
