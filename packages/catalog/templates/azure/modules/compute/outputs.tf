output "function_names" {
  description = "Function app names by node id."
  value       = { for k, v in azurerm_function_app_flex_consumption.this : k => v.name }
}

output "function_hostnames" {
  description = "Function app host names by node id."
  value       = { for k, v in azurerm_function_app_flex_consumption.this : k => v.default_hostname }
}

output "insights_id" {
  description = "Application Insights component."
  value       = azurerm_application_insights.this.id
}
