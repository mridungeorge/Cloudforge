output "resource_group_name" {
  description = "Resource group that holds the environment."
  value       = azurerm_resource_group.this.name
}

output "resource_group_id" {
  description = "Id of the resource group."
  value       = azurerm_resource_group.this.id
}

output "location" {
  description = "Region of the environment."
  value       = azurerm_resource_group.this.location
}

output "suffix" {
  description = "Suffix for globally unique names."
  value       = random_string.suffix.result
}

output "tenant_id" {
  description = "Entra tenant of the deployment."
  value       = data.azurerm_client_config.current.tenant_id
}

output "workspace_id" {
  description = "Log Analytics workspace."
  value       = azurerm_log_analytics_workspace.this.id
}

output "secret_vault_ids" {
  description = "Secret vaults by node id."
  value       = { for k, v in azurerm_key_vault.this : k => v.id }
}

output "secret_vault_uris" {
  description = "Secret vault addresses by node id."
  value       = { for k, v in azurerm_key_vault.this : k => v.vault_uri }
}

output "identity_ids" {
  description = "Workload identity ids by node id."
  value       = { for k, v in azurerm_user_assigned_identity.this : k => v.id }
}

output "client_ids" {
  description = "Workload identity client ids by node id."
  value       = { for k, v in azurerm_user_assigned_identity.this : k => v.client_id }
}

output "principal_ids" {
  description = "Workload identity principal ids by node id."
  value       = { for k, v in azurerm_user_assigned_identity.this : k => v.principal_id }
}

output "object_id" {
  description = "Object id of whoever runs Terraform."
  value       = data.azurerm_client_config.current.object_id
}
