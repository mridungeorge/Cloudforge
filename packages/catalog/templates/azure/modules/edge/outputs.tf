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

output "backend_pool_ids" {
  description = "Backend pool of each load balancer, for scale sets to join."
  value = {
    for k, v in azurerm_application_gateway.this :
    k => one([for pool in v.backend_address_pool : pool.id if pool.name == "backend"])
  }
}

output "cdn_hostnames" {
  description = "Front Door endpoint names by node id."
  value       = { for k, v in azurerm_cdn_frontdoor_endpoint.this : k => v.host_name }
}

output "name_servers" {
  description = "Delegate each domain to these name servers."
  value       = { for k, v in azurerm_dns_zone.this : k => v.name_servers }
}

output "static_site_hostnames" {
  description = "Static site host names by node id."
  value       = { for k, v in azurerm_static_web_app.this : k => v.default_host_name }
}
