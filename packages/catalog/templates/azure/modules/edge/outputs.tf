output "api_endpoints" {
  description = "API addresses by node id."
  value       = { for k, v in azurerm_api_management.this : k => v.gateway_url }
}

output "api_ids" {
  description = "API Management ids by node id."
  value       = { for k, v in azurerm_api_management.this : k => v.id }
}
