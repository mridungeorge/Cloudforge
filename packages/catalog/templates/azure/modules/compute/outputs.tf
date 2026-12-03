output "function_names" {
  description = "Function app names by node id."
  value       = { for k, v in azurerm_function_app_flex_consumption.this : k => v.name }
}

output "function_hostnames" {
  description = "Function app host names by node id."
  value       = { for k, v in azurerm_function_app_flex_consumption.this : k => v.default_hostname }
}

output "insights_ids" {
  description = "Application Insights components."
  value       = { for i, v in azurerm_application_insights.this : "app" => v.id }
}

output "container_fqdns" {
  description = "Container app host names by node id."
  value       = { for k, v in azurerm_container_app.this : k => v.ingress[0].fqdn }
}

output "scale_set_ids" {
  description = "Virtual machine scale set ids by node id."
  value       = { for k, v in azurerm_linux_virtual_machine_scale_set.this : k => v.id }
}

output "vm_ids" {
  description = "Single virtual machine ids by node id."
  value       = { for k, v in azurerm_linux_virtual_machine.this : k => v.id }
}

output "cluster_names" {
  description = "Kubernetes cluster names by node id."
  value       = { for k, v in azurerm_kubernetes_cluster.this : k => v.name }
}
